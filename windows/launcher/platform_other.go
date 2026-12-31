//go:build !windows

package main

import (
	"errors"
	"os/exec"
)

// The local HTTP manager can be tested on a non-Windows build host.
func hideConsole(cmd *exec.Cmd)       {}
func showWindow(string, string) error { return errors.New("Windows x64 required") }
func main()                           { panic("Use windows/build.py to cross-compile for Windows") }
