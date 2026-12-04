//go:build !darwin && !windows

package main

import (
	"context"
	"errors"
	"net"
	"os"
	"path/filepath"
	"runtime"
)

func exeSuffix() string                                  { return "" }
func defaultData() (string, error)                       { return "", errors.New("unsupported platform") }
func corePath(app, core string) string                   { return filepath.Join(app, core) }
func helperPath(app string) string                       { return filepath.Join(app, "installer") }
func serviceCorePath(core string) (string, error)        { return "", errors.New("unsupported platform") }
func findApps() ([]string, error)                        { return nil, errors.New("unsupported platform") }
func nativeArch() string                                 { return runtime.GOARCH }
func isElevated() bool                                   { return false }
func elevate([]string) error                             { return errors.New("unsupported platform") }
func stageApproved(string, string, string, string) error { return errors.New("unsupported platform") }
func appRunning(string) bool                             { return false }
func validEndpoint(string, string) bool                  { return false }
func serviceEndpoint(string) bool                        { return false }
func controllerPaths(string, settings) ([]string, error) { return nil, nil }
func dialIPC(context.Context, string) (net.Conn, error) {
	return nil, errors.New("unsupported platform")
}
func publishFile(staged, target string) error { return os.Rename(staged, target) }
