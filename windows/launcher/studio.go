package main

import (
	"bufio"
	"context"
	"crypto/rand"
	"embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"os/exec"
	"strconv"
	"strings"
	"sync"
	"time"
)

//go:embed ui
var page embed.FS

type studio struct {
	root, host, token string
	port              int
	mu                sync.Mutex
	busy              bool
	message, problem  string
	worker            *worker
	link              string
	cancel            context.CancelFunc
	done              chan struct{}
	testStacks        io.Writer // set only by the disposable integration test
}

type operation struct {
	Action string
	Models []string
	Mirror bool
}

type worker struct {
	cmd    *exec.Cmd
	input  io.WriteCloser
	exited chan struct{}
}

func newStudio(root string, port int) *studio {
	key := make([]byte, 32)
	if _, err := rand.Read(key); err != nil {
		panic(err)
	}
	return &studio{root: root, port: port, host: "127.0.0.1:" + strconv.Itoa(port), token: hex.EncodeToString(key)}
}

func (s *studio) update(message string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.message = message
}

func (s *studio) stopWorker() {
	s.mu.Lock()
	current := s.worker
	s.worker = nil
	s.link = ""
	s.mu.Unlock()
	if current == nil {
		return
	}
	current.input.Close()
	select {
	case <-current.exited:
	case <-time.After(10 * time.Second):
		current.cmd.Process.Kill()
		<-current.exited
	}
}

func (s *studio) shutdown() {
	s.mu.Lock()
	cancel, done := s.cancel, s.done
	s.mu.Unlock()
	if cancel != nil {
		cancel()
	}
	if done != nil {
		<-done
	}
	s.stopWorker()
}

func (s *studio) start(ctx context.Context) error {
	enabled := []string{}
	for _, m := range engines {
		if prepared(s.root, m) {
			enabled = append(enabled, m)
		}
	}
	if len(enabled) == 0 {
		return errors.New("请先安装或校验至少一个模型 · Install or verify a model first")
	}
	s.update("正在打开工作台 · Starting Voice Studio")
	cmd := s.command(context.Background(), python(venv), "-I", "-B", "-X", "utf8", "-u", "app/server.py",
		"--port", "0", "--manager-port", strconv.Itoa(s.port))
	if s.testStacks != nil {
		cmd.Args = append(cmd.Args, "--test-stacks")
		cmd.Stderr = s.testStacks
	}
	cmd.Env = append(cmd.Env, "VOICE_STUDIO_MODELS="+strings.Join(enabled, ","))
	in, err := cmd.StdinPipe()
	if err != nil {
		return err
	}
	output, err := cmd.StdoutPipe()
	if err != nil {
		return err
	}
	if err = cmd.Start(); err != nil {
		return err
	}
	w := &worker{cmd, in, make(chan struct{})}
	ready := make(chan int, 1)
	go func() {
		scan := bufio.NewScanner(output)
		offered := false
		for scan.Scan() {
			if !offered && strings.HasPrefix(scan.Text(), "STUDIO_PORT=") {
				p, err := strconv.Atoi(strings.TrimPrefix(scan.Text(), "STUDIO_PORT="))
				if err == nil && p > 0 && p <= 65535 {
					ready <- p
					offered = true
				}
			}
		}
		cmd.Wait()
		close(w.exited)
		s.mu.Lock()
		if s.worker == w {
			s.link = ""
			s.problem = "本地服务已停止 · The local service exited"
		}
		s.mu.Unlock()
	}()
	s.mu.Lock()
	s.worker = w
	s.mu.Unlock()
	select {
	case port := <-ready:
		s.mu.Lock()
		s.link = fmt.Sprintf("http://127.0.0.1:%d/", port)
		s.mu.Unlock()
		return nil
	case <-ctx.Done():
		return ctx.Err()
	case <-w.exited:
		return errors.New("启动失败，请校验模型 · Startup failed, verify the installation")
	case <-time.After(50 * time.Second):
		s.stopWorker()
		return errors.New("本地引擎启动超时 · Engine startup timed out")
	}
}

func (s *studio) begin(req operation) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.busy {
		return errors.New("请稍候 · Already working")
	}
	if req.Action != "start" {
		if (req.Action != "install" && req.Action != "check") || len(req.Models) < 1 || len(req.Models) > 3 {
			return errors.New("请选择模型 · Select at least one model")
		}
		seen := map[string]bool{}
		for _, m := range req.Models {
			if (m != "voxcpm" && m != "qwen3" && m != "sovits") || seen[m] {
				return errors.New("Invalid model")
			}
			seen[m] = true
		}
	}
	ctx, cancel := context.WithCancel(context.Background())
	s.cancel = cancel
	done := make(chan struct{})
	s.done = done
	s.busy = true
	s.problem = ""
	s.link = ""
	s.message = "准备中 · Getting ready"
	go func() {
		defer close(done)
		defer cancel()
		s.stopWorker()
		var err error
		if req.Action == "start" {
			err = s.start(ctx)
		} else {
			err = s.setup(ctx, req)
		}
		s.mu.Lock()
		defer s.mu.Unlock()
		s.busy = false
		s.message = ""
		if err != nil {
			s.problem = err.Error()
		} else if req.Action != "start" {
			s.message = "校验完成，可以离线使用 · Verified and ready to use offline"
		}
	}()
	return nil
}

func (s *studio) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.Header().Set("Cross-Origin-Resource-Policy", "same-origin")
	w.Header().Set("Referrer-Policy", "no-referrer")
	w.Header().Set("Content-Security-Policy", "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
	origin := r.Header.Get("Origin")
	if r.Host != s.host || (r.URL.Path != "/" && origin != "" && origin != "http://"+s.host) {
		http.Error(w, "Forbidden", 403)
		return
	}
	if r.Method == "GET" {
		switch r.URL.Path {
		case "/", "/setup.css", "/setup.js", "/studio.ico":
			name := r.URL.Path
			contentType := map[string]string{"/": "text/html; charset=utf-8", "/setup.js": "text/javascript; charset=utf-8", "/setup.css": "text/css; charset=utf-8", "/studio.ico": "image/x-icon"}
			w.Header().Set("Content-Type", contentType[name])
			if name == "/" {
				name = "/index.html"
			}
			data, err := page.ReadFile("ui" + name)
			if err != nil {
				http.NotFound(w, r)
				return
			}
			w.Write(data)
			return
		case "/status":
			if site := r.Header.Get("Sec-Fetch-Site"); site != "" && site != "none" && site != "same-origin" {
				http.Error(w, "Forbidden", 403)
				return
			}
			models := map[string]bool{}
			for _, name := range engines {
				models[name] = prepared(s.root, name)
			}
			s.mu.Lock()
			result := map[string]any{"busy": s.busy, "message": s.message, "error": s.problem, "models": models,
				"token": s.token, "version": version, "url": s.link}
			s.mu.Unlock()
			w.Header().Set("Content-Type", "application/json")
			json.NewEncoder(w).Encode(result)
			return
		}
	}
	if r.Method == "POST" && r.URL.Path == "/action" {
		if origin != "http://"+s.host || r.Header.Get("X-Studio-Token") != s.token {
			http.Error(w, "Forbidden", 403)
			return
		}
		body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 1024))
		var req operation
		if err != nil || json.Unmarshal(body, &req) != nil {
			http.Error(w, "Invalid request", 400)
			return
		}
		if err = s.begin(req); err != nil {
			http.Error(w, err.Error(), 409)
			return
		}
		w.WriteHeader(202)
		return
	}
	http.NotFound(w, r)
}

func run(root string) error {
	if err := unpack(root, bundle); err != nil {
		return err
	}
	listener, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		return err
	}
	defer listener.Close()
	s := newStudio(root, listener.Addr().(*net.TCPAddr).Port)
	service := &http.Server{Handler: s, ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 10 * time.Second, IdleTimeout: 20 * time.Second}
	go service.Serve(listener)
	err = showWindow("http://"+s.host+"/", root)
	service.Close()
	s.shutdown()
	return err
}
