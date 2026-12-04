package main

import (
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"strings"
	"unicode/utf16"

	"github.com/Microsoft/go-winio"
)

func exeSuffix() string           { return ".exe" }
func psQuote(value string) string { return "'" + strings.ReplaceAll(value, "'", "''") + "'" }
func powershell(script string) ([]byte, error) {
	words := utf16.Encode([]rune("$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false); $OutputEncoding=[Console]::OutputEncoding; " + script))
	data := make([]byte, len(words)*2)
	for i, v := range words {
		binary.LittleEndian.PutUint16(data[i*2:], v)
	}
	return exec.Command("powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.StdEncoding.EncodeToString(data)).CombinedOutput()
}
func defaultData() (string, error) {
	root := os.Getenv("APPDATA")
	if root == "" {
		return "", fmt.Errorf("APPDATA is unavailable")
	}
	return filepath.Join(root, appID), nil
}
func corePath(app, core string) string { return filepath.Join(app, core+".exe") }
func helperPath(app string) string {
	return filepath.Join(app, "resources", "clash-verge-service-install.exe")
}
func serviceCorePath(core string) (string, error) {
	output, err := powershell("[Console]::Write([Environment]::GetFolderPath('CommonApplicationData'))")
	if err != nil {
		return "", err
	}
	return filepath.Join(strings.TrimSpace(string(output)), "clash-verge-service", "cores", core), nil
}
func findApps() ([]string, error) {
	output, err := powershell(`$paths=@(); Get-CimInstance Win32_Process -Filter "Name = 'clash-verge.exe'" | ForEach-Object { if ($_.ExecutablePath) {$paths += Split-Path -LiteralPath $_.ExecutablePath} }; foreach($root in @('HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*','HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*','HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*')) { Get-ItemProperty $root -ErrorAction SilentlyContinue | Where-Object {$_.DisplayName -like 'Clash Verge*'} | ForEach-Object {if($_.InstallLocation){$paths += $_.InstallLocation}} }; ConvertTo-Json -InputObject @($paths | Select-Object -Unique) -Compress`)
	var paths []string
	if err == nil {
		_ = json.Unmarshal(output, &paths)
	}
	for _, root := range []string{os.Getenv("ProgramFiles"), filepath.Join(os.Getenv("LOCALAPPDATA"), "Programs")} {
		for _, name := range []string{"Clash Verge", "Clash Verge Rev"} {
			paths = append(paths, filepath.Join(root, name))
		}
	}
	return paths, nil
}
func nativeArch() string {
	arch := os.Getenv("PROCESSOR_ARCHITEW6432")
	if arch == "" {
		arch = os.Getenv("PROCESSOR_ARCHITECTURE")
	}
	switch strings.ToLower(arch) {
	case "arm64":
		return "arm64"
	case "amd64":
		return "amd64"
	}
	return runtime.GOARCH
}
func isElevated() bool {
	out, err := powershell(`[Console]::Write(([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator))`)
	return err == nil && strings.EqualFold(strings.TrimSpace(string(out)), "true")
}
func elevate(args []string) error {
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	var quoted []string
	for _, arg := range args {
		quoted = append(quoted, windowsQuote(arg))
	}
	output, err := powershell("$p=Start-Process -FilePath " + psQuote(exe) + " -ArgumentList " + psQuote(strings.Join(quoted, " ")) + " -Verb RunAs -Wait -PassThru; if($p.ExitCode -ne 0){throw ('Installer failed: '+$p.ExitCode)}")
	if err != nil {
		return fmt.Errorf("管理员安装未完成：%w: %s", err, strings.TrimSpace(string(output)))
	}
	return nil
}

// CommandLineToArgvW quoting, including a trailing backslash inside quotes.
func windowsQuote(arg string) string {
	var b strings.Builder
	b.WriteByte('"')
	slashes := 0
	for _, ch := range arg {
		if ch == '\\' {
			slashes++
			continue
		}
		if ch == '"' {
			b.WriteString(strings.Repeat("\\", slashes*2+1))
			b.WriteRune(ch)
		} else {
			b.WriteString(strings.Repeat("\\", slashes))
			b.WriteRune(ch)
		}
		slashes = 0
	}
	b.WriteString(strings.Repeat("\\", slashes*2))
	b.WriteByte('"')
	return b.String()
}
func stageApproved(helper, core, source, _ string) error {
	output, err := exec.Command(helper, "--prepare-install", "--core-only", "--prompt", "Install Mihomo DIRECT system DNS core", "--core", core, source).CombinedOutput()
	if err != nil {
		return fmt.Errorf("官方核心安装器失败：%w: %s", err, strings.TrimSpace(string(output)))
	}
	return nil
}
func appRunning(app string) bool {
	out, err := powershell("$found=@(Get-CimInstance Win32_Process -Filter \"Name = 'clash-verge.exe'\" | Where-Object {$_.ExecutablePath -eq " + psQuote(filepath.Join(app, "clash-verge.exe")) + "}); [Console]::Write($found.Count)")
	return err != nil || strings.TrimSpace(string(out)) != "0"
}
func validEndpoint(path, _ string) bool {
	return strings.HasPrefix(strings.ToLower(path), `\\.\pipe\verge-mihomo`) && !strings.ContainsAny(path, "\r\n")
}
func serviceEndpoint(path string) bool {
	return validEndpoint(path, "") && !strings.Contains(strings.ToLower(path), "sidecar")
}
func controllerPaths(_ string, config settings) ([]string, error) {
	// The generated YAML can retain the sidecar pipe while service mode is active.
	// Both names use SHA-256 of the original user's SID; preserve it across UAC.
	key := regexp.MustCompile(`-[0-9a-f]{64}$`).FindString(strings.ToLower(config.Pipe))
	if key != "" {
		key = key[1:]
	} else {
		out, err := powershell(`[Console]::Write([Security.Principal.WindowsIdentity]::GetCurrent().User.Value)`)
		if err != nil {
			return nil, err
		}
		key = fmt.Sprintf("%x", sha256.Sum256([]byte(strings.TrimSpace(string(out)))))
	}
	return []string{`\\.\pipe\verge-mihomo-production-` + key, config.Pipe, `\\.\pipe\verge-mihomo-sidecar-release-` + key}, nil
}
func dialIPC(ctx context.Context, path string) (net.Conn, error) {
	return winio.DialPipeContext(ctx, path)
}
func publishFile(staged, target string) error {
	if err := os.Rename(staged, target); err == nil {
		return nil
	}
	if _, err := os.Stat(target); err != nil {
		return err
	}
	f, err := os.CreateTemp(filepath.Dir(target), ".mihomo-displaced-*")
	if err != nil {
		return err
	}
	old := f.Name()
	f.Close()
	os.Remove(old)
	if err = os.Rename(target, old); err != nil {
		return err
	}
	if err = os.Rename(staged, target); err != nil {
		restoreErr := os.Rename(old, target)
		return fmt.Errorf("publish: %v; restore: %v", err, restoreErr)
	}
	if err = os.Remove(old); err != nil {
		fmt.Println("旧核心退出后可删除暂存文件：", old)
	}
	return nil
}
