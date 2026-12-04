package main

import (
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func fixture(t *testing.T) (plan, string) {
	t.Helper()
	dir := filepath.Join(t.TempDir(), "用户 资料's folder")
	if err := os.Mkdir(dir, 0700); err != nil {
		t.Fatal(err)
	}
	p := plan{Target: filepath.Join(dir, "app-core"), Service: filepath.Join(dir, "service-core"), Data: dir}
	for path, value := range map[string]string{p.Target: "original app", p.Service: "original service", filepath.Join(dir, "candidate"): "new core"} {
		if err := os.WriteFile(path, []byte(value), 0755); err != nil {
			t.Fatal(err)
		}
	}
	p.Stage = func(source string) error { return replaceFile(source, p.Service) }
	return p, filepath.Join(dir, "candidate")
}

func contents(t *testing.T, path, want string) {
	t.Helper()
	data, err := os.ReadFile(path)
	if err != nil || string(data) != want {
		t.Fatalf("%s = %q, %v; want %q", path, data, err, want)
	}
}

func TestInstallAndRestoreSeparateCopies(t *testing.T) {
	p, candidate := fixture(t)
	p.Restart = func(version string) error {
		if version != "new" {
			t.Fatalf("wrong restart: %s", version)
		}
		return nil
	}
	if _, err := replaceTransaction(p, candidate, candidate, "old service version", "new"); err != nil {
		t.Fatal(err)
	}
	contents(t, p.Target, "new core")
	contents(t, p.Service, "new core")
	saved, err := lastBackup(p)
	if err != nil {
		t.Fatal(err)
	}
	contents(t, saved.AppFile, "original app")
	contents(t, saved.ServiceFile, "original service")
	p.Restart = func(version string) error {
		if version != "old service version" {
			t.Fatalf("wrong restore: %s", version)
		}
		return nil
	}
	if _, err = replaceTransaction(p, saved.AppFile, saved.ServiceFile, "new", saved.LiveVersion); err != nil {
		t.Fatal(err)
	}
	contents(t, p.Target, "original app")
	contents(t, p.Service, "original service")
}

func TestPartialServiceFailureRollsBackBothCopies(t *testing.T) {
	p, candidate := fixture(t)
	calls := 0
	p.Stage = func(source string) error {
		calls++
		if err := replaceFile(source, p.Service); err != nil {
			return err
		}
		if calls == 1 {
			return errors.New("simulated partial installer failure")
		}
		return nil
	}
	var restarted []string
	p.Restart = func(version string) error { restarted = append(restarted, version); return nil }
	_, err := replaceTransaction(p, candidate, candidate, "old", "new")
	if err == nil || !strings.Contains(err.Error(), "已恢复原核心") {
		t.Fatal(err)
	}
	contents(t, p.Target, "original app")
	contents(t, p.Service, "original service")
	if calls != 2 || len(restarted) != 1 || restarted[0] != "old" {
		t.Fatalf("calls=%d restarts=%v", calls, restarted)
	}
}

func TestFailedRestartRollsBackAndChecksOriginal(t *testing.T) {
	p, candidate := fixture(t)
	calls := 0
	p.Restart = func(version string) error {
		calls++
		if version == "new" {
			return errors.New("new core unhealthy")
		}
		if version != "old" {
			t.Fatal(version)
		}
		return nil
	}
	_, err := replaceTransaction(p, candidate, candidate, "old", "new")
	if err == nil || calls != 2 {
		t.Fatalf("%v calls=%d", err, calls)
	}
	contents(t, p.Target, "original app")
	contents(t, p.Service, "original service")
}

func TestRollbackFailureIsReported(t *testing.T) {
	p, candidate := fixture(t)
	p.Restart = func(string) error { return errors.New("controller unavailable") }
	_, err := replaceTransaction(p, candidate, candidate, "old", "new")
	if err == nil || !strings.Contains(err.Error(), "自动恢复未完成") {
		t.Fatal(err)
	}
}

func TestCorruptBackupCannotBeRestored(t *testing.T) {
	p, candidate := fixture(t)
	if _, err := replaceTransaction(p, candidate, candidate, "old", "new"); err != nil {
		t.Fatal(err)
	}
	saved, err := lastBackup(p)
	if err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(saved.ServiceFile, []byte("changed"), 0700); err != nil {
		t.Fatal(err)
	}
	if _, err = lastBackup(p); err == nil {
		t.Fatal("accepted modified backup")
	}
	contents(t, p.Target, "new core")
	contents(t, p.Service, "new core")
}

func TestRepeatedInstallPreservesOriginalBackup(t *testing.T) {
	p, candidate := fixture(t)
	first, err := replaceTransaction(p, candidate, candidate, "old", "new")
	if err != nil {
		t.Fatal(err)
	}
	second, err := replaceTransaction(p, candidate, candidate, "new", "new")
	if err != nil || second != "" {
		t.Fatalf("repeat: %q %v", second, err)
	}
	saved, err := lastBackup(p)
	if err != nil {
		t.Fatal(err)
	}
	if filepath.Dir(saved.AppFile) != first {
		t.Fatal("original backup was replaced")
	}
	contents(t, saved.AppFile, "original app")
}

func TestSidecarOnlyAndWrongDestination(t *testing.T) {
	p, candidate := fixture(t)
	p.Service = ""
	p.Stage = func(string) error { t.Fatal("sidecar installation staged a service"); return nil }
	if _, err := replaceTransaction(p, candidate, "", "", "new"); err != nil {
		t.Fatal(err)
	}
	p.Target = filepath.Join(p.Data, "different-app")
	if _, err := lastBackup(p); err == nil {
		t.Fatal("accepted backup for another application")
	}
}

func TestHashAndConfigurationParsing(t *testing.T) {
	p, candidate := fixture(t)
	if err := verifyHash(candidate, strings.Repeat("0", 64)); err == nil {
		t.Fatal("accepted incorrect hash")
	}
	path := filepath.Join(p.Data, "settings.yaml")
	if err := os.WriteFile(path, []byte("clash_core: verge-mihomo-alpha\nsecret: 'space and quote '' test'\nexternal-controller-unix: '/tmp/example.sock'\n"), 0600); err != nil {
		t.Fatal(err)
	}
	s, err := loadSettings(path)
	if err != nil || s.Core != "verge-mihomo-alpha" || s.Secret != "space and quote ' test" || s.Unix != "/tmp/example.sock" {
		t.Fatalf("settings parse failed: %v", err)
	}
}
