//go:build windows

package main

import (
	"bytes"
	"context"
	"encoding/binary"
	"encoding/json"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strings"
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
	origin, running := s.link, s.worker
	s.mu.Unlock()
	defer func() {
		s.stopWorker()
		if !running.cmd.ProcessState.Success() {
			t.Errorf("studio worker exited with %s", running.cmd.ProcessState)
		}
	}()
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
	// Import, save, and reopen only the shipped synthetic sample. The temporary
	// path includes spaces and non-ASCII characters, as do real Windows libraries.
	// The young presenter used for the preset test is under five seconds.
	// This separate fixture retains 8.29 seconds after silence trimming.
	sample, err := os.ReadFile(filepath.Join(root, "app", "presets", "mature_f.wav"))
	if err != nil {
		t.Fatal(err)
	}
	prompt := ""
	if model == "sovits" {
		var recognition struct{ Text string }
		result := post("transcribe", map[string]any{"audio": sample}, 200)
		if err := json.Unmarshal(result, &recognition); err != nil || recognition.Text == "" {
			t.Fatal("expected a local transcript", err)
		}
		prompt = recognition.Text
		t.Log("Verified local audio import and transcription")
	}
	var saved struct{ Voice string }
	result := post("saveVoice", map[string]any{"audio": sample, "prompt": prompt}, 200)
	if err := json.Unmarshal(result, &saved); err != nil || saved.Voice == "" {
		t.Fatal("expected a saved sample", err)
	}
	var playback struct{ Audio []byte }
	result = post("voiceSample", map[string]any{"voice": saved.Voice}, 200)
	if err := json.Unmarshal(result, &playback); err != nil || !bytes.HasPrefix(playback.Audio, []byte("RIFF")) {
		t.Fatal("expected a playable reference", err)
	}
	// Normalized playback is mono 24 kHz PCM16. Fine-tuning needs six seconds
	// and the short-reference path accepts at most ten for GPT-SoVITS.
	if len(playback.Audio) < 6*24000*2+44 || len(playback.Audio) > 10*24000*2+44 {
		t.Fatal("synthetic fixture is outside the fine-tuning reference range")
	}
	t.Log("Verified voice library save and playback")

	type status struct {
		Phase, File, Message, Voice, Label string
		Profile                            struct{ Variants map[string]bool }
	}
	wait := func(label string) status {
		t.Helper()
		last := ""
		for {
			var state status
			if err := json.Unmarshal(get("api/status"), &state); err != nil {
				t.Fatal(err)
			}
			if state.Phase != "busy" {
				return state
			}
			if state.Message != last {
				last = state.Message
				t.Log(model, label, last)
			}
			select {
			case <-ctx.Done():
				t.Fatal(ctx.Err())
			case <-time.After(time.Second):
			}
		}
	}
	generate := func(caseName string, extra map[string]any, rate uint32) status {
		t.Helper()
		data := map[string]any{"model": model, "text": "你好，欢迎来到声音工作台。", "style": "original", "language": "chinese", "seed": 1120, "review": false}
		for k, v := range extra {
			data[k] = v
		}
		post("generate", data, 202)
		state := wait(caseName)
		expected, _ := extra["voice"].(string)
		if state.Phase != "done" || state.Voice != expected {
			t.Fatal(caseName, state.Phase, state.Message)
		}
		audio := get("audio/" + url.PathEscape(state.File))
		if len(audio) < int(rate) || string(audio[:4]) != "RIFF" || binary.LittleEndian.Uint32(audio[24:28]) != rate ||
			binary.LittleEndian.Uint16(audio[22:24]) != 1 || binary.LittleEndian.Uint16(audio[34:36]) != 16 ||
			bytes.Count(audio[100:], []byte{0}) == len(audio)-100 {
			t.Fatal("invalid WAV")
		}
		t.Logf("Verified %s, %d Hz WAV, %d bytes (%s)", model, rate, len(audio), caseName)
		return state
	}
	generate("preset", map[string]any{"preset": "young_f"}, rates[model])
	switch model {
	case "voxcpm":
		generate("expressive voice", map[string]any{"voice": saved.Voice, "style": "chat"}, 48000)
	case "qwen3":
		generate("speaker only", map[string]any{"voice": saved.Voice, "speakerOnly": true}, 24000)
	case "sovits":
		generate("V2 Pro Plus", map[string]any{"voice": saved.Voice, "variant": "v2"}, 32000)
		post("train", map[string]any{"voice": saved.Voice}, 200)
		state := wait("fine-tuning")
		profile := filepath.Join(local, "VoiceStudio", "音色", saved.Voice, ".sovits", "voice.safetensors")
		if state.Phase == "error" && strings.HasPrefix(state.Message, "微调后未通过音色或读音复核") && !exists(profile) {
			t.Log("Verified evaluation veto on synthetic clip, original retained")
			return
		}
		if state.Phase != "tuned" || state.Voice != saved.Voice || len(state.Profile.Variants) == 0 || !exists(profile) {
			t.Fatal("fine-tuning", state.Phase, state.Message)
		}
		for _, v := range []string{"v5", "v2"} {
			if _, ok := state.Profile.Variants[v]; ok {
				rate := map[string]uint32{"v5": 48000, "v2": 32000}[v]
				check := generate("tuned "+v, map[string]any{"voice": saved.Voice, "variant": v, "tuned": true}, rate)
				if !strings.Contains(check.Label, "个人微调") {
					t.Fatal("profile was not applied")
				}
			}
		}
	}
}
