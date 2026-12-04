package main

import (
	"context"
	"fmt"
	"net"
	"net/http"
	"testing"
	"time"
)

func checkController(t *testing.T, listener net.Listener, path string) {
	t.Helper()
	version := "old"
	server := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer local-test-secret" {
			w.WriteHeader(401)
			return
		}
		switch r.URL.Path {
		case "/version":
			fmt.Fprintf(w, `{"version":%q}`, version)
		case "/restart":
			if r.Method != "POST" {
				w.WriteHeader(405)
				return
			}
			version = "new"
			w.WriteHeader(204)
		default:
			w.WriteHeader(404)
		}
	})}
	go server.Serve(listener)
	t.Cleanup(func() { server.Close() })
	c := &controller{client: &http.Client{Timeout: time.Second, Transport: &http.Transport{DisableKeepAlives: true, DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) { return dialIPC(ctx, path) }}}, secret: "local-test-secret"}
	if v, err := c.version(); err != nil || v != "old" {
		t.Fatalf("version %q: %v", v, err)
	}
	if err := c.restart("new"); err != nil {
		t.Fatal(err)
	}
}
