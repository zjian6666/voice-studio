// The executable carries project sources and synthetic examples only.
// Public downloads are confined to an explicit installation operation.
package main

import (
	"archive/zip"
	"bufio"
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

const (
	version     = "1.3.0-beta.1"
	wheelURL    = "https://files.pythonhosted.org/packages/07/5d/eb80c6eff2a9f7d5cf35ec84fda323b74aa0054145db28baf72d35a7a301/uv-0.9.26-py3-none-win_amd64.whl"
	wheelDigest = "0315fc321f5644b12118f9928086513363ed9b29d74d99f1539fda1b6b5478ab"
	uvDigest    = "adcd6ab39b136f2864c5ef2ed9d1665c27fdc3385694c48aa44b96d55f258c63"
	venv        = ".runtime/venv"
	speechEnv   = ".runtime/sovits/env"
)

var bundle []byte // Set at build time by windows/build.py.
var engines = []string{"voxcpm", "qwen3", "sovits"}

func fileHash(path string) string {
	f, err := os.Open(path)
	if err != nil {
		return ""
	}
	defer f.Close()
	h := sha256.New()
	if _, err := io.Copy(h, f); err != nil {
		return ""
	}
	return hex.EncodeToString(h.Sum(nil))
}

func atomicWrite(dest string, data []byte) error {
	if err := os.MkdirAll(filepath.Dir(dest), 0700); err != nil {
		return err
	}
	f, err := os.CreateTemp(filepath.Dir(dest), ".studio-*")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	_, err = f.Write(data)
	closed := f.Close()
	if err != nil {
		return err
	}
	if closed != nil {
		return closed
	}
	return os.Rename(f.Name(), dest)
}

func unpack(root string, data []byte) error {
	z, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if err != nil {
		return err
	}
	for _, f := range z.File {
		name := f.Name
		if !fs.ValidPath(name) || !filepath.IsLocal(name) || strings.ContainsAny(name, ":\\") || !f.Mode().IsRegular() || f.UncompressedSize64 > 2<<20 {
			return errors.New("Invalid file in the bundled application")
		}
		dest := filepath.Join(root, filepath.FromSlash(name))
		r, err := f.Open()
		if err != nil {
			return err
		}
		content, err := io.ReadAll(r)
		r.Close()
		if err != nil {
			return err
		}
		if fmt.Sprintf("%x", sha256.Sum256(content)) != fileHash(dest) {
			if err := atomicWrite(dest, content); err != nil {
				return err
			}
		}
	}
	return nil
}

func python(folder string) string {
	return filepath.Join(folder, "Scripts", "python.exe")
}

func exists(path string) bool {
	st, err := os.Stat(path)
	return err == nil && st.Mode().IsRegular() && st.Size() > 0
}

// Some upstream __init__.py files are deliberately empty. Check the size
// against their manifest entry without rehashing gigabytes on each UI poll.
const emptySHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"

func prepared(root string, model string) bool {
	if !exists(filepath.Join(root, python(venv))) {
		return false
	}
	base := "windows"
	prefix := "models/VoxCPM2/"
	if model == "qwen3" {
		prefix = "models/Qwen3-TTS-12Hz-1.7B-Base/"
	}
	if model == "sovits" {
		if !exists(filepath.Join(root, python(speechEnv))) {
			return false
		}
		base = "sovits"
		prefix = ""
	}
	raw, err := os.ReadFile(filepath.Join(root, base, "SHA256SUMS"))
	if err != nil {
		return false
	}
	count := 0
	for _, line := range strings.Split(string(raw), "\n") {
		pair := strings.Fields(line)
		if len(pair) != 2 || !strings.HasPrefix(pair[1], prefix) {
			continue
		}
		file := pair[1]
		if base == "sovits" {
			file = ".runtime/sovits/" + file
		}
		st, err := os.Stat(filepath.Join(root, file))
		if err != nil || !st.Mode().IsRegular() || (st.Size() == 0) != (pair[0] == emptySHA256) {
			return false
		}
		count++
	}
	stamp, err := os.ReadFile(filepath.Join(root, ".runtime", "verified", model))
	return err == nil && count > 0 && string(stamp) == version
}

func (s *studio) tool(ctx context.Context) (string, error) {
	dest := filepath.Join(s.root, ".runtime", "bin", "uv.exe")
	if fileHash(dest) == uvDigest {
		return dest, nil
	}
	s.update("准备 Python 管理工具 · Downloading uv (23 MB)")
	req, err := http.NewRequestWithContext(ctx, "GET", wheelURL, nil)
	if err != nil {
		return "", err
	}
	client := http.Client{Timeout: 20 * time.Minute, CheckRedirect: func(req *http.Request, via []*http.Request) error {
		if len(via) > 4 || req.URL.Scheme != "https" {
			return errors.New("Invalid redirect")
		}
		return nil
	}}
	resp, err := client.Do(req)
	if err != nil {
		return "", err
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 {
		return "", fmt.Errorf("uv download: HTTP %d", resp.StatusCode)
	}
	raw, err := io.ReadAll(io.LimitReader(resp.Body, 25<<20))
	if err != nil {
		return "", err
	}
	if fmt.Sprintf("%x", sha256.Sum256(raw)) != wheelDigest {
		return "", errors.New("uv wheel SHA-256 mismatch")
	}
	z, err := zip.NewReader(bytes.NewReader(raw), int64(len(raw)))
	if err != nil {
		return "", err
	}
	r, err := z.Open("uv-0.9.26.data/scripts/uv.exe")
	if err != nil {
		return "", err
	}
	defer r.Close()
	exe, err := io.ReadAll(io.LimitReader(r, 65<<20))
	if err != nil {
		return "", err
	}
	if fmt.Sprintf("%x", sha256.Sum256(exe)) != uvDigest {
		return "", errors.New("uv.exe SHA-256 mismatch")
	}
	if err := atomicWrite(dest, exe); err != nil {
		return "", err
	}
	return dest, nil
}

func (s *studio) command(ctx context.Context, program string, args ...string) *exec.Cmd {
	if !filepath.IsAbs(program) {
		program = filepath.Join(s.root, program)
	}
	cmd := exec.CommandContext(ctx, program, args...)
	cmd.Dir = s.root
	env := []string{}
	for _, item := range os.Environ() {
		key, _, _ := strings.Cut(strings.ToUpper(item), "=")
		if strings.HasPrefix(key, "UV_") || strings.HasPrefix(key, "PYTHON") || strings.HasPrefix(key, "PIP_") ||
			strings.HasPrefix(key, "HF_") || strings.HasPrefix(key, "VOICE_STUDIO_") {
			continue
		}
		env = append(env, item)
	}
	cmd.Env = append(env, "UV_NO_CONFIG=1", "UV_NO_PROGRESS=1", "UV_PYTHON_INSTALL_DIR="+filepath.Join(s.root, ".runtime", "python"),
		"UV_CACHE_DIR="+filepath.Join(s.root, ".runtime", "cache"), "UV_HTTP_TIMEOUT=200", "PYTHONUTF8=1",
		"HF_HUB_OFFLINE=1", "TRANSFORMERS_OFFLINE=1", "DO_NOT_TRACK=1")
	hideConsole(cmd)
	return cmd
}

func (s *studio) run(ctx context.Context, program string, args ...string) error {
	cmd := s.command(ctx, program, args...)
	output, err := cmd.StdoutPipe()
	if err != nil {
		return err
	}
	cmd.Stderr = cmd.Stdout
	if err = cmd.Start(); err != nil {
		return err
	}
	scan := bufio.NewScanner(output)
	scan.Buffer(make([]byte, 4096), 1024*1024)
	var last []string
	for scan.Scan() {
		line := strings.TrimSpace(scan.Text())
		if line == "" {
			continue
		}
		last = append(last, line)
		if len(last) > 5 {
			last = last[1:]
		}
		if strings.HasPrefix(line, "Download") || strings.HasPrefix(line, "Verified") || strings.HasPrefix(line, "Installing") {
			s.update(line)
		}
	}
	if scan.Err() != nil {
		cmd.Process.Kill()
	}
	if err = cmd.Wait(); err != nil {
		return fmt.Errorf("%w\n%s", err, strings.Join(last, "\n"))
	}
	return scan.Err()
}

func (s *studio) deps(ctx context.Context, uv, env, lock string) error {
	interpreter := python(env)
	if !exists(filepath.Join(s.root, interpreter)) {
		s.update("创建独立 Python 3.12 环境 · Preparing Python")
		if err := s.run(ctx, uv, "venv", "--python", "3.12", "--managed-python", env); err != nil {
			return err
		}
	}
	s.update("安装本地依赖 · Installing " + lock)
	return s.run(ctx, uv, "pip", "install", "--python", interpreter, "--require-hashes", "--no-deps", "-r", "windows/"+lock+".lock")
}

func (s *studio) setup(ctx context.Context, req operation) error {
	if req.Action == "install" {
		uv, err := s.tool(ctx)
		if err != nil {
			return err
		}
		mainLock := "base"
		for _, m := range req.Models {
			if m != "sovits" {
				mainLock = "torch"
			}
		}
		if err = s.deps(ctx, uv, venv, mainLock); err != nil {
			return err
		}
		if mainLock == "torch" {
			if err = s.deps(ctx, uv, venv, "engines"); err != nil {
				return err
			}
		}
		for _, m := range req.Models {
			if m == "sovits" {
				if err = s.deps(ctx, uv, speechEnv, "sovits"); err != nil {
					return err
				}
			}
		}
	}
	s.update("核对运行环境 · Checking local dependencies")
	for _, m := range req.Models {
		env := venv
		if m == "sovits" {
			env = speechEnv
		}
		if err := s.run(ctx, python(env), "-I", "-B", "-X", "utf8", "windows/validate.py", m); err != nil {
			return err
		}
	}
	if err := s.run(ctx, python(venv), "-I", "-B", "-X", "utf8", "windows/validate.py", "base"); err != nil {
		return err
	}
	s.update("核对模型文件 · Checking SHA-256")
	args := []string{"-I", "-B", "-X", "utf8", "-u", "tools/assets.py", "--platform", "windows"}
	if req.Action == "install" {
		args = append(args, "--download")
		if req.Mirror {
			args = append(args, "--mirror")
		}
	} else {
		args = append(args, "--check")
	}
	// Each completed engine is immediately reusable if a later download fails.
	for _, m := range req.Models {
		if err := s.run(ctx, python(venv), append(args, "--models", m)...); err != nil {
			return err
		}
		if err := atomicWrite(filepath.Join(s.root, ".runtime", "verified", m), []byte(version)); err != nil {
			return err
		}
	}
	return nil
}
