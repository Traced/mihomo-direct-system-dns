package main

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"time"

	"gopkg.in/yaml.v3"
)

const appID = "io.github.clash-verge-rev.clash-verge-rev"

type options struct {
	App, Data, Package         string
	Restore, Check, Yes, Pause bool
}

type metadata struct {
	Version  string `json:"custom_version"`
	Platform string `json:"platform"`
	Arch     string `json:"arch"`
	SHA      string `json:"binary_sha256"`
}

type settings struct {
	Core   string `yaml:"clash_core"`
	Unix   string `yaml:"external-controller-unix"`
	Pipe   string `yaml:"external-controller-pipe"`
	Secret string `yaml:"secret"`
}

type controller struct {
	client *http.Client
	secret string
}

func (c *controller) request(method, path string) ([]byte, error) {
	request, err := http.NewRequest(method, "http://localhost"+path, strings.NewReader("{}"))
	if err != nil {
		return nil, err
	}
	request.Header.Set("Content-Type", "application/json")
	if c.secret != "" {
		request.Header.Set("Authorization", "Bearer "+c.secret)
	}
	response, err := c.client.Do(request)
	if err != nil {
		return nil, err
	}
	defer response.Body.Close()
	if response.StatusCode < 200 || response.StatusCode >= 300 {
		return nil, fmt.Errorf("core API returned HTTP %d", response.StatusCode)
	}
	return io.ReadAll(io.LimitReader(response.Body, 1<<20))
}

func (c *controller) version() (string, error) {
	data, err := c.request("GET", "/version")
	if err != nil {
		return "", err
	}
	var value struct {
		Version string `json:"version"`
	}
	if err = json.Unmarshal(data, &value); err != nil || value.Version == "" {
		return "", errors.New("invalid core version response")
	}
	return value.Version, nil
}

func (c *controller) restart(expected string) error {
	// The old core can close its controller before returning the restart response.
	_, restartErr := c.request("POST", "/restart")
	deadline := time.Now().Add(30 * time.Second)
	var last error
	for time.Now().Before(deadline) {
		version, err := c.version()
		if err == nil && version == expected {
			return nil
		}
		last = fmt.Errorf("wanted %q, received %q (%v)", expected, version, err)
		time.Sleep(500 * time.Millisecond)
	}
	return fmt.Errorf("core did not restart successfully: %v; %w", restartErr, last)
}

func commandVersion(path string) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	output, err := exec.CommandContext(ctx, path, "-v").CombinedOutput()
	if err != nil {
		return "", fmt.Errorf("cannot run core version check: %w", err)
	}
	fields := strings.Fields(string(output))
	if len(fields) < 3 || (fields[0] != "Mihomo" && fields[0] != "Clash") {
		return "", errors.New("file is not a recognized Mihomo core")
	}
	return fields[2], nil
}

func loadSettings(path string) (settings, error) {
	var result settings
	data, err := os.ReadFile(path)
	if os.IsNotExist(err) {
		return result, nil
	}
	if err != nil {
		return result, err
	}
	err = yaml.Unmarshal(data, &result)
	return result, err
}

func findController(data string, config settings) (*controller, string, string, error) {
	paths, err := controllerPaths(data, config)
	if err != nil {
		return nil, "", "", err
	}
	seen := map[string]bool{}
	for _, endpoint := range paths {
		if endpoint == "" || seen[endpoint] || !validEndpoint(endpoint, data) {
			continue
		}
		seen[endpoint] = true
		c := &controller{client: &http.Client{Timeout: 2 * time.Second, Transport: &http.Transport{DisableKeepAlives: true, DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) { return dialIPC(ctx, endpoint) }}}, secret: config.Secret}
		if version, e := c.version(); e == nil {
			return c, endpoint, version, nil
		}
	}
	return nil, "", "", nil
}

func resolveApp(requested string) (string, error) {
	if requested != "" {
		return filepath.Abs(strings.Trim(strings.TrimSpace(requested), "\""))
	}
	candidates, err := findApps()
	if err != nil {
		return "", err
	}
	var found []string
	seen := map[string]bool{}
	for _, candidate := range candidates {
		candidate, err = filepath.EvalSymlinks(candidate)
		if err != nil || seen[candidate] {
			continue
		}
		if _, err := os.Stat(corePath(candidate, "verge-mihomo")); err == nil {
			found = append(found, candidate)
			seen[candidate] = true
		}
	}
	if len(found) == 1 {
		return found[0], nil
	}
	if len(found) > 1 {
		return "", fmt.Errorf("发现多个 Clash Verge，请使用 --app 指定一个：%v", found)
	}
	fmt.Println("没有自动找到 Clash Verge。请输入 Clash Verge.app 的完整路径（Windows 输入安装目录）：")
	reader := bufio.NewReader(os.Stdin)
	line, _ := reader.ReadString('\n')
	if strings.TrimSpace(line) == "" {
		return "", errors.New("没有选择安装目录")
	}
	return resolveApp(line)
}

func run(o options) error {
	if runtime.GOOS != "darwin" && runtime.GOOS != "windows" {
		return errors.New("此安装器只支持 macOS 和 Windows")
	}
	var err error
	if o.Package == "" {
		exe, e := os.Executable()
		if e != nil {
			return e
		}
		o.Package = filepath.Dir(exe)
	}
	o.Package, err = filepath.Abs(o.Package)
	if err != nil {
		return err
	}
	if o.Data == "" {
		o.Data, err = defaultData()
		if err != nil {
			return err
		}
	}
	o.Data, err = filepath.Abs(o.Data)
	if err != nil {
		return err
	}
	if info, e := os.Stat(o.Data); e != nil || !info.IsDir() {
		return errors.New("请先启动一次 Clash Verge，创建用户配置目录后再安装")
	}
	o.App, err = resolveApp(o.App)
	if err != nil {
		return err
	}
	verge, err := loadSettings(filepath.Join(o.Data, "verge.yaml"))
	if err != nil {
		return err
	}
	if verge.Core == "" {
		verge.Core = "verge-mihomo"
	}
	if verge.Core != "verge-mihomo" && verge.Core != "verge-mihomo-alpha" {
		return errors.New("不支持的核心名称")
	}
	p := plan{Target: corePath(o.App, verge.Core), Helper: helperPath(o.App), Data: o.Data, Core: verge.Core + exeSuffix()}
	if err = ordinary(p.Target); err != nil {
		return fmt.Errorf("没有找到可替换的核心：%w", err)
	}
	if err = ordinary(p.Helper); err != nil {
		return fmt.Errorf("需要带官方核心安装器的 Clash Verge Rev 2.5.10 或兼容版本：%w", err)
	}
	service, err := serviceCorePath(p.Core)
	if err != nil {
		return err
	}
	if _, err = os.Lstat(service); err == nil {
		p.Service = service
	} else if !os.IsNotExist(err) && isElevated() {
		return err
	}

	var source, serviceSource, expected string
	if !o.Restore {
		data, e := os.ReadFile(filepath.Join(o.Package, "BUILD-METADATA.json"))
		if e != nil {
			return e
		}
		var m metadata
		if err = json.Unmarshal(data, &m); err != nil {
			return err
		}
		if m.Platform != runtime.GOOS || m.Arch != nativeArch() {
			return fmt.Errorf("下载包是 %s/%s，此电脑需要 %s/%s", m.Platform, m.Arch, runtime.GOOS, nativeArch())
		}
		source = filepath.Join(o.Package, "mihomo"+exeSuffix())
		if err = verifyHash(source, m.SHA); err != nil {
			return err
		}
		expected, err = commandVersion(source)
		if err != nil {
			return err
		}
		if expected != m.Version || !strings.Contains(expected, "direct-system-dns") {
			return errors.New("核心版本与下载包不一致")
		}
		serviceSource = source
	}
	fmt.Printf("客户端：%s\n核心：%s\n", o.App, p.Core)
	if p.Service != "" {
		fmt.Println("检测到服务核心，将通过官方安装器同步更新。")
	}
	if o.Check {
		config, e := loadSettings(filepath.Join(o.Data, "clash-verge.yaml"))
		if e != nil {
			return e
		}
		c, endpoint, version, e := findController(o.Data, config)
		if e != nil {
			return e
		}
		if c != nil {
			fmt.Printf("正在运行：%s\n本机控制接口：%s\n", version, endpoint)
		} else if appRunning(o.App) {
			return errors.New("客户端正在运行，但无法连接本机核心控制接口")
		}
		fmt.Println("检查通过；未修改文件或重启核心。")
		return nil
	}
	if !o.Yes {
		fmt.Println("安装/恢复会短暂重启代理连接，订阅和规则不变。按 Enter 继续，Ctrl+C 取消。")
		if _, err = bufio.NewReader(os.Stdin).ReadString('\n'); err != nil {
			return err
		}
	}
	if !isElevated() {
		args := []string{"--app", o.App, "--data-dir", o.Data, "--package-dir", o.Package, "--yes"}
		if o.Restore {
			args = append(args, "--restore")
		}
		if o.Pause {
			args = append(args, "--pause")
		}
		return elevate(args)
	}
	// Resolve protected paths again after elevation, preserving the invoking user's data directory.
	if _, err = os.Stat(service); err == nil {
		p.Service = service
	} else if !os.IsNotExist(err) {
		return err
	}
	if p.Service != "" {
		if err = ordinary(p.Service); err != nil {
			return err
		}
	}
	lock := filepath.Join(filepath.Dir(p.Target), ".direct-system-dns-install.lock")
	if err = os.Mkdir(lock, 0700); err != nil {
		return fmt.Errorf("无法取得安装锁（可能已有安装器运行）：%w", err)
	}
	defer os.Remove(lock)

	config, err := loadSettings(filepath.Join(o.Data, "clash-verge.yaml"))
	if err != nil {
		return err
	}
	c, endpoint, liveVersion, err := findController(o.Data, config)
	if err != nil {
		return err
	}
	if c != nil {
		p.Restart = c.restart
	} else if appRunning(o.App) {
		return errors.New("Clash Verge 正在运行，但无法连接本机核心控制接口；请先修复核心或退出客户端后重试")
	}
	if p.Service == "" && serviceEndpoint(endpoint) && liveVersion != "" {
		return errors.New("当前服务目录不受支持，未修改核心")
	}
	if o.Restore {
		saved, e := lastBackup(p)
		if e != nil {
			return e
		}
		source, serviceSource, expected = saved.AppFile, saved.ServiceFile, saved.LiveVersion
		versionFile := source
		if p.Service != "" && serviceEndpoint(endpoint) {
			versionFile = serviceSource
		}
		expected, err = commandVersion(versionFile)
		if err != nil {
			return err
		}
	}
	p.Stage = func(path string) error { return stageApproved(p.Helper, p.Core, path, o.Data) }
	backup, err := replaceTransaction(p, source, serviceSource, liveVersion, expected)
	if err != nil {
		return err
	}
	if backup != "" {
		fmt.Printf("完成。备份保存在：%s\n", backup)
	} else {
		fmt.Println("核心文件已是所选版本，保留了已有备份。")
	}
	if p.Restart != nil {
		fmt.Printf("已验证正在运行的核心版本：%s\n", expected)
	} else {
		fmt.Println("文件已替换。请启动 Clash Verge，在设置中确认核心版本。")
	}
	return nil
}

func main() {
	var o options
	flag.StringVar(&o.App, "app", "", "Clash Verge.app path or Windows installation directory")
	flag.StringVar(&o.Data, "data-dir", "", "Clash Verge user data directory")
	flag.StringVar(&o.Package, "package-dir", "", "Directory containing the downloaded core and metadata")
	flag.BoolVar(&o.Restore, "restore", false, "Restore the last saved core")
	flag.BoolVar(&o.Check, "check", false, "Read-only preflight")
	flag.BoolVar(&o.Yes, "yes", false, "Skip confirmation")
	flag.BoolVar(&o.Pause, "pause", false, "Wait before closing the console")
	flag.Parse()
	err := run(o)
	if err != nil {
		fmt.Fprintln(os.Stderr, "失败：", err)
	}
	if o.Pause && (err != nil || isElevated()) {
		fmt.Println("按 Enter 关闭窗口。")
		_, _ = bufio.NewReader(os.Stdin).ReadString('\n')
	}
	if err != nil {
		os.Exit(1)
	}
}
