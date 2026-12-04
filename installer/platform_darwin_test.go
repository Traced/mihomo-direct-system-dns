package main

import (
	"net"
	"os"
	"path/filepath"
	"testing"
)

func TestNativeUnixController(t *testing.T) {
	dir, err := os.MkdirTemp("/tmp", "mihomo-installer-")
	if err != nil {
		t.Fatal(err)
	}
	defer os.RemoveAll(dir)
	path := filepath.Join(dir, "verge-mihomo.sock")
	if !validEndpoint(path, dir) {
		t.Fatal("valid local socket rejected")
	}
	if validEndpoint("/tmp/other.sock", dir) {
		t.Fatal("unrelated socket accepted")
	}
	listener, err := net.Listen("unix", path)
	if err != nil {
		t.Fatal(err)
	}
	checkController(t, listener, path)
}
