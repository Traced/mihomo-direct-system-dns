package main

import (
	"bufio"
	"fmt"
	"github.com/Microsoft/go-winio"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestRunningExecutableReplacement(t *testing.T) {
	if os.Getenv("MIHOMO_INSTALLER_TEST_CHILD") == "1" {
		fmt.Println("ready")
		_, _ = bufio.NewReader(os.Stdin).ReadString('\n')
		return
	}
	source, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	target := filepath.Join(t.TempDir(), "正在运行 core.exe")
	if err = copyExclusive(source, target); err != nil {
		t.Fatal(err)
	}
	cmd := exec.Command(target, "-test.run=^TestRunningExecutableReplacement$")
	cmd.Env = append(os.Environ(), "MIHOMO_INSTALLER_TEST_CHILD=1")
	stdin, err := cmd.StdinPipe()
	if err != nil {
		t.Fatal(err)
	}
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	if err = cmd.Start(); err != nil {
		t.Fatal(err)
	}
	defer func() { stdin.Close(); cmd.Wait() }()
	if line, e := bufio.NewReader(stdout).ReadString('\n'); e != nil || strings.TrimSpace(line) != "ready" {
		t.Fatalf("child not ready: %q %v", line, e)
	}
	if err = replaceFile(source, target); err != nil {
		t.Fatal(err)
	}
	want, _ := digest(source)
	if err = verifyHash(target, want); err != nil {
		t.Fatal(err)
	}
}

func TestNativePipeController(t *testing.T) {
	path := fmt.Sprintf(`\\.\pipe\verge-mihomo-installer-test-%d-%d`, os.Getpid(), time.Now().UnixNano())
	if !validEndpoint(path, "") {
		t.Fatal("valid pipe rejected")
	}
	if validEndpoint(`\\server\pipe\verge-mihomo`, "") {
		t.Fatal("remote pipe accepted")
	}
	listener, err := winio.ListenPipe(path, nil)
	if err != nil {
		t.Fatal(err)
	}
	checkController(t, listener, path)
}

func TestWindowsArgumentQuoting(t *testing.T) {
	for input, want := range map[string]string{`C:\Program Files\Clash Verge\`: `"C:\Program Files\Clash Verge\\"`, `a"b`: `"a\"b"`, `normal`: `"normal"`} {
		if got := windowsQuote(input); got != want {
			t.Fatalf("%q -> %q, want %q", input, got, want)
		}
	}
}

func TestWindowsControllerIdentityAndUnicode(t *testing.T) {
	key := strings.Repeat("a", 64)
	paths, err := controllerPaths("", settings{Pipe: `\\.\pipe\verge-mihomo-sidecar-release-` + key})
	if err != nil || paths[0] != `\\.\pipe\verge-mihomo-production-`+key {
		t.Fatalf("service endpoint did not preserve the original owner: %v %v", paths, err)
	}
	value := `C:\用户 资料\Clash Verge's\`
	out, err := powershell("[Console]::Write(" + psQuote(value) + ")")
	if err != nil || string(out) != value {
		t.Fatalf("Unicode path round trip: %q %v", out, err)
	}
}
