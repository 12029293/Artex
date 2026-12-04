package main

import (
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"time"
	"unsafe"
)

func main() {
	root := filepath.Dir(os.Args[0])

	// 1. Start PostgreSQL hidden if not already running.
	pgIsReady := filepath.Join(root, "pg", "pgsql", "bin", "pg_isready.exe")
	if err := exec.Command(pgIsReady, "-h", "127.0.0.1", "-p", "5432", "-q").Run(); err != nil {
		pgStart := filepath.Join(root, "pg", "pg_start.cmd")
		cmd := exec.Command("cmd.exe", "/c", pgStart)
		cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000}
		_ = cmd.Start()
		for i := 0; i < 60; i++ {
			time.Sleep(time.Second)
			if err := exec.Command(pgIsReady, "-h", "127.0.0.1", "-p", "5432", "-q").Run(); err == nil {
				break
			}
		}
	}

	// 2. Start ARTeX hidden in the background (no console window).
	artex := filepath.Join(root, "artex.exe")
	cmd := exec.Command(artex, "-addr", "127.0.0.1:8787")
	cmd.Dir = root
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000}
	_ = cmd.Start()

	// 3. Wait for HTTP then open browser.
	for i := 0; i < 60; i++ {
		time.Sleep(time.Second)
		conn, err := net.DialTimeout("tcp", "127.0.0.1:8787", time.Second)
		if err == nil {
			conn.Close()
			break
		}
	}

	url := "http://127.0.0.1:8787"
	ptr, _ := syscall.UTF16PtrFromString(url)
	verb, _ := syscall.UTF16PtrFromString("open")
	shell32 := syscall.NewLazyDLL("shell32.dll")
	shell32.NewProc("ShellExecuteW").Call(0, uintptr(unsafe.Pointer(verb)), uintptr(unsafe.Pointer(ptr)), 0, 0, 1)

	// 4. Keep this launcher alive so the taskbar shows ARTeX (not cmd).
	// The server runs as a child process; we stay alive to hold the window.
	select {}
}
