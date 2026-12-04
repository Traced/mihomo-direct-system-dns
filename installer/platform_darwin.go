package main

import (
	"context"
	"fmt"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"syscall"
)

func exeSuffix() string { return "" }
func defaultData() (string, error) {
	home, e := os.UserHomeDir()
	return filepath.Join(home, "Library", "Application Support", appID), e
}
func corePath(app, core string) string { return filepath.Join(app, "Contents", "MacOS", core) }
func helperPath(app string) string {
	return filepath.Join(app, "Contents", "Resources", "resources", "clash-verge-service-install")
}
func serviceCorePath(core string) (string, error) {
	return filepath.Join("/Library/Application Support/clash-verge-service/cores", core), nil
}
func findApps() ([]string, error) {
	home, err := os.UserHomeDir()
	if err != nil {
		return nil, err
	}
	var found []string
	for _, dir := range []string{"/Applications", filepath.Join(home, "Applications")} {
		apps, _ := filepath.Glob(filepath.Join(dir, "*.app"))
		for _, app := range apps {
			out, e := exec.Command("/usr/libexec/PlistBuddy", "-c", "Print :CFBundleIdentifier", filepath.Join(app, "Contents", "Info.plist")).Output()
			if e == nil && strings.TrimSpace(string(out)) == appID {
				found = append(found, app)
			}
		}
	}
	return found, nil
}
func nativeArch() string {
	out, _ := exec.Command("/usr/sbin/sysctl", "-n", "hw.optional.arm64").Output()
	if strings.TrimSpace(string(out)) == "1" {
		return "arm64"
	}
	return runtime.GOARCH
}
func isElevated() bool { return os.Geteuid() == 0 }
func elevate(args []string) error {
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	cmd := exec.Command("/usr/bin/sudo", append([]string{"--", exe}, args...)...)
	cmd.Stdin, cmd.Stdout, cmd.Stderr = os.Stdin, os.Stdout, os.Stderr
	return cmd.Run()
}
func stageApproved(helper, core, source, data string) error {
	info, err := os.Stat(data)
	if err != nil {
		return err
	}
	gid := info.Sys().(*syscall.Stat_t).Gid
	cmd := exec.Command(helper, "--prepare-install", "--core-only", "--gid", strconv.FormatUint(uint64(gid), 10), "--prompt", "Install Mihomo DIRECT system DNS core", "--core", core, source)
	output, err := cmd.CombinedOutput()
	if err != nil {
		return fmt.Errorf("官方核心安装器失败：%w: %s", err, strings.TrimSpace(string(output)))
	}
	return nil
}
func appRunning(app string) bool {
	executable, err := exec.Command("/usr/libexec/PlistBuddy", "-c", "Print :CFBundleExecutable", filepath.Join(app, "Contents", "Info.plist")).Output()
	if err != nil {
		return false
	}
	target := filepath.Join(app, "Contents", "MacOS", strings.TrimSpace(string(executable)))
	output, err := exec.Command("/bin/ps", "-axo", "comm=").Output()
	if err != nil {
		return true
	}
	for _, line := range strings.Split(string(output), "\n") {
		if strings.TrimSpace(line) == target {
			return true
		}
	}
	return false
}
func validEndpoint(path, data string) bool {
	base := filepath.Base(path)
	if !filepath.IsAbs(path) || (base != "verge-mihomo.sock" && base != "verge-mihomo-dev.sock") {
		return false
	}
	if strings.HasPrefix(filepath.Clean(path), filepath.Clean(data)+"/") || serviceEndpoint(path) {
		return true
	}
	// Sidecar sockets live in the invoking user's Darwin temporary directory.
	parent, e := os.Stat(filepath.Dir(path))
	owner, e2 := os.Stat(data)
	return e == nil && e2 == nil && strings.Contains(filepath.Clean(path), "/var/folders/") && parent.Sys().(*syscall.Stat_t).Uid == owner.Sys().(*syscall.Stat_t).Uid
}
func controllerPaths(data string, config settings) ([]string, error) {
	info, err := os.Stat(data)
	if err != nil {
		return nil, err
	}
	uid := info.Sys().(*syscall.Stat_t).Uid
	return []string{fmt.Sprintf("/var/run/clash-verge-service/users/%d/verge-mihomo.sock", uid), config.Unix, filepath.Join(data, "verge-mihomo.sock")}, nil
}
func serviceEndpoint(path string) bool {
	return strings.HasPrefix(filepath.Clean(path), "/var/run/clash-verge-service/users/") || strings.HasPrefix(filepath.Clean(path), "/private/var/run/clash-verge-service/users/")
}
func dialIPC(ctx context.Context, path string) (net.Conn, error) {
	return (&net.Dialer{}).DialContext(ctx, "unix", path)
}
func publishFile(staged, target string) error { return os.Rename(staged, target) }
