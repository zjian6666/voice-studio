//go:build windows

package main

import (
	"bytes"
	"context"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"testing"
	"time"
)

// Opt-in test. Uses the same downloader, environment builder and Python supervisor
// as the desktop but writes only to a new temporary library.
func TestInstallAndSynthesize(t *testing.T) {
	model := os.Getenv("STUDIO_TEST_MODEL")
	if model == "" {
		t.Skip("opt in to the multi-gigabyte installation test with STUDIO_TEST_MODEL")
	}
	rates := map[string]uint32{"voxcpm": 48000, "qwen3": 24000, "sovits": 48000}
	if rates[model] == 0 {
		t.Fatal("unknown test model")
	}
	local := filepath.Join(t.TempDir(), "测试 Studio")
	t.Setenv("LOCALAPPDATA", local)
	root := filepath.Join(local, "VoiceStudio", "app")
	if err := unpack(root, bundle); err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 55*time.Minute)
	defer cancel()
	s := newStudio(root, 32001)
	s.testStacks = os.Stderr
	defer s.shutdown()
	t.Log("Installing", model)
	if err := s.setup(ctx, operation{Action: "install", Models: []string{model}}); err != nil {
		t.Fatal(err)
	}
	if !prepared(root, model) {
		t.Fatal("model missing after install")
	}
	t.Log("Verified installation", model)
	if err := s.setup(ctx, operation{Action: "check", Models: []string{model}}); err != nil {
		t.Fatal(err)
	}
	if err := s.start(ctx); err != nil {
		t.Fatal(err)
	}
	t.Log("Started local service", model)
	s.mu.Lock()
	origin := s.link
	s.mu.Unlock()
	client := &http.Client{Timeout: 8 * time.Minute}
	get := func(path string) []byte {
		res, err := client.Get(origin + path)
		if err != nil {
			t.Fatal(err)
		}
		defer res.Body.Close()
		if res.StatusCode != 200 {
			t.Fatal(path, res.Status)
		}
		raw, err := io.ReadAll(res.Body)
		if err != nil {
			t.Fatal(err)
		}
		return raw
	}
	var info struct {
		Token   string
		Voices  []string
		Models  map[string]struct{ Ready bool }
		Presets map[string]any
	}
	if err := json.Unmarshal(get("api/info"), &info); err != nil {
		t.Fatal(err)
	}
	if len(info.Voices) != 0 || len(info.Presets) != 8 || !info.Models[model].Ready || info.Token == "" {
		t.Fatal("unexpected fresh library")
	}
	if !bytes.Contains(get(""), []byte("声音工作台")) {
		t.Fatal("missing site")
	}
	post := func(operation string, data map[string]any, status int) []byte {
		t.Helper()
		body, err := json.Marshal(data)
		if err != nil {
			t.Fatal(err)
		}
		req, err := http.NewRequestWithContext(ctx, "POST", origin+"api/"+operation, bytes.NewReader(body))
		if err != nil {
			t.Fatal(err)
		}
		req.Header.Set("Origin", origin[:len(origin)-1])
		req.Header.Set("X-Vox-Token", info.Token)
		req.Header.Set("Content-Type", "application/json")
		resp, err := client.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		defer resp.Body.Close()
		dataOut, err := io.ReadAll(resp.Body)
		if err != nil || resp.StatusCode != status {
			t.Fatal(operation, resp.Status, err, string(dataOut))
		}
		return dataOut
	}
	variants := []string{"v5"}
	var sample []byte
	var recognition struct{ Text string }
	if model == "sovits" {
		// Exercise audio import and ASR with a synthetic sample in the disposable library.
		var err error
		sample, err = os.ReadFile(filepath.Join(root, "app", "presets", "young_f.wav"))
		if err != nil {
			t.Fatal(err)
		}
		result := post("transcribe", map[string]any{"audio": sample}, 200)
		if err := json.Unmarshal(result, &recognition); err != nil || recognition.Text == "" {
			t.Fatal("expected a local transcript", err)
		}
		t.Log("Verified local audio import and transcription")
		variants = append(variants, "v2")
	}
	for _, variant := range variants {
		data := map[string]any{"model": model, "text": "你好，欢迎来到声音工作台。", "preset": "young_f", "style": "original", "language": "chinese", "seed": 1120, "variant": variant, "review": false}
		if variant == "v2" {
			delete(data, "preset")
			data["audio"], data["prompt"] = sample, recognition.Text
		}
		post("generate", data, 202)
		last := ""
		for {
			var state struct{ Phase, File, Message string }
			if err := json.Unmarshal(get("api/status"), &state); err != nil {
				t.Fatal(err)
			}
			if state.Phase == "done" {
				audio := get("audio/" + url.PathEscape(state.File))
				rate := rates[model]
				if variant == "v2" {
					rate = 32000
				}
				if len(audio) < int(rate) || string(audio[:4]) != "RIFF" || binary.LittleEndian.Uint32(audio[24:28]) != rate ||
					bytes.Count(audio[100:], []byte{0}) == len(audio)-100 {
					t.Fatal("invalid WAV")
				}
				t.Log(fmt.Sprintf("Verified %s, %d Hz WAV, %d bytes", model, rate, len(audio)))
				break
			}
			if state.Phase != "busy" {
				t.Fatal(state.Phase, state.Message)
			}
			if state.Message != last {
				last = state.Message
				t.Log(model, variant, last)
			}
			select {
			case <-ctx.Done():
				t.Fatal(ctx.Err())
			case <-time.After(time.Second):
			}
		}
	}
}
