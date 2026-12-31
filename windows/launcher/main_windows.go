//go:build windows

package main

import (
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"unsafe"
)

func hideConsole(cmd *exec.Cmd) {
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000} // CREATE_NO_WINDOW
}

func message(text string) {
	title, _ := syscall.UTF16PtrFromString("声音工作台 · Voice Studio")
	content, _ := syscall.UTF16PtrFromString(text)
	syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW").Call(
		0, uintptr(unsafe.Pointer(content)), uintptr(unsafe.Pointer(title)), 0x40)
}

func desktop() error {
	cache, err := os.UserCacheDir()
	if err != nil {
		return err
	}
	// A single manager owns the per-user engine files and worker processes.
	name, _ := syscall.UTF16PtrFromString("Local\\VoiceStudio.Desktop.1")
	handle, _, e := syscall.NewLazyDLL("kernel32.dll").NewProc("CreateMutexW").Call(0, 0, uintptr(unsafe.Pointer(name)))
	if handle == 0 {
		return e
	}
	defer syscall.CloseHandle(syscall.Handle(handle))
	if e == syscall.ERROR_ALREADY_EXISTS {
		return errors.New("声音工作台已打开，请切换到现有窗口。\nVoice Studio is already running.")
	}
	return run(filepath.Join(cache, "VoiceStudio", "app"))
}

func showWindow(url, root string) error {
	var browsers []string
	for _, app := range []string{"Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"} {
		for _, key := range []string{"ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"} {
			if base := os.Getenv(key); filepath.IsAbs(base) {
				browsers = append(browsers, filepath.Join(base, app))
			}
		}
	}
	for _, browser := range browsers {
		if !exists(browser) {
			continue
		}
		profile := filepath.Join(root, ".runtime", "browser", filepath.Base(browser))
		cmd := exec.Command(browser, "--app="+url, "--user-data-dir="+profile,
			"--no-first-run", "--no-default-browser-check", "--disable-background-mode",
			"--disable-sync", "--disable-extensions", "--disable-background-networking",
			"--window-size=1240,880")
		if err := cmd.Start(); err != nil {
			continue
		}
		cmd.Wait()
		return nil
	}
	return errors.New("需要 Microsoft Edge 或 Google Chrome。\nInstall Microsoft Edge or Google Chrome to open the local application window.")
}

func main() {
	if len(os.Args) == 3 && os.Args[1] == "--check-bundle" {
		// Extract only the built-in program to a new test folder. No network, registry or library access.
		if err := os.Mkdir(os.Args[2], 0700); err != nil {
			os.Exit(2)
		}
		if err := unpack(os.Args[2], bundle); err != nil {
			os.Exit(3)
		}
		return
	}
	if err := desktop(); err != nil {
		message(fmt.Sprint(err))
		os.Exit(1)
	}
}
