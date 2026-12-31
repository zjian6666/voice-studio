package main

import (
	"archive/zip"
	"bytes"
	"encoding/json"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestManager(t *testing.T) {
	s := newStudio(t.TempDir(), 12345)
	request := func(method, path, host, origin, token, data string) *httptest.ResponseRecorder {
		r := httptest.NewRequest(method, "http://"+host+path, strings.NewReader(data))
		r.Header.Set("Origin", origin)
		r.Header.Set("X-Studio-Token", token)
		w := httptest.NewRecorder()
		s.ServeHTTP(w, r)
		return w
	}
	local := "http://" + s.host
	for _, path := range []string{"/", "/setup.css", "/setup.js", "/studio.ico", "/status"} {
		response := request("GET", path, s.host, "", "", "")
		if response.Code != 200 || response.Body.Len() == 0 {
			t.Fatal(path, response.Code)
		}
	}
	if request("GET", "/status", "other.example", "", "", "").Code != 403 {
		t.Fatal("host")
	}
	if request("POST", "/action", s.host, "http://other.example", s.token, "{}").Code != 403 {
		t.Fatal("origin")
	}
	if request("POST", "/action", s.host, local, "", "{}").Code != 403 {
		t.Fatal("token")
	}
	if request("GET", "/.runtime/secret", s.host, "", "", "").Code != 404 {
		t.Fatal("paths")
	}
	for _, v := range []string{
		`{"action":"check","models":["../../bad"]}`, `{"action":"install","models":[]}`,
		`{"action":"install","models":["qwen3","qwen3"]}`, `{"action":"open"}`,
	} {
		if request("POST", "/action", s.host, local, s.token, v).Code != 409 {
			t.Fatal(v)
		}
	}
	if request("POST", "/action", s.host, local, s.token, `{"action":"start"}`).Code != 202 {
		t.Fatal("start")
	}
	<-s.done
	var state struct {
		Error string
		Busy  bool
	}
	if err := json.Unmarshal(request("GET", "/status", s.host, "", "", "").Body.Bytes(), &state); err != nil || state.Error == "" || state.Busy {
		t.Fatal(state)
	}
	s.shutdown()
}

func TestPayload(t *testing.T) {
	if len(bundle) == 0 {
		t.Skip("run windows/build.py to test the assembled application")
	}
	root := filepath.Join(t.TempDir(), "声音工作台 空格", "app")
	if err := unpack(root, bundle); err != nil {
		t.Fatal(err)
	}
	if err := unpack(root, bundle); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"app/index.html", "app/server.py", "app/presets/young_m.wav", "tools/assets.py", "windows/torch.lock", "sovits/worker.py", "licenses/Go.txt"} {
		if !exists(filepath.Join(root, name)) {
			t.Fatal(name)
		}
	}
	if _, err := os.Stat(filepath.Join(root, ".runtime")); !os.IsNotExist(err) {
		t.Fatal("unexpected runtime")
	}
}

func TestRejectPaths(t *testing.T) {
	for _, path := range []string{"../outside", "/abs", "x:\\outside", "foo\\bar"} {
		var buffer bytes.Buffer
		w := zip.NewWriter(&buffer)
		f, _ := w.Create(path)
		f.Write([]byte("test"))
		w.Close()
		if unpack(t.TempDir(), buffer.Bytes()) == nil {
			t.Fatal(path)
		}
	}
}

func TestSovitsReadiness(t *testing.T) {
	root := t.TempDir()
	write := func(name string, data []byte) {
		t.Helper()
		if err := atomicWrite(filepath.Join(root, name), data); err != nil {
			t.Fatal(err)
		}
	}
	initFile := "repo/GPT_SoVITS/AR/__init__.py"
	modelFile := "artifacts/example.bin"
	asset := func(name string) string { return ".runtime/sovits/" + name }
	for _, env := range []string{venv, speechEnv} {
		write(python(env), []byte("python"))
	}
	write(asset(modelFile), []byte("example"))
	hash := fileHash(filepath.Join(root, asset(modelFile)))
	write("sovits/SHA256SUMS", []byte(emptySHA256+"  "+initFile+"\n"+hash+"  "+modelFile+"\n"))
	write(".runtime/verified/sovits", []byte(version))
	if prepared(root, "sovits") {
		t.Fatal("missing package marker accepted")
	}
	write(asset(initFile), nil)
	if !prepared(root, "sovits") {
		t.Fatal("valid empty package marker rejected")
	}
	write(asset(initFile), []byte("unexpected"))
	if prepared(root, "sovits") {
		t.Fatal("unexpected data in an empty file accepted")
	}
	write(asset(initFile), nil)
	write(asset(modelFile), nil)
	if prepared(root, "sovits") {
		t.Fatal("truncated model accepted")
	}
}
