package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"time"
)

type plan struct {
	Target, Service, Helper, Data, Core string
	Stage                               func(string) error
	Restart                             func(string) error
}

type backupRecord struct {
	Target, Service, AppFile, ServiceFile, AppSHA, ServiceSHA, LiveVersion string
}

func ordinary(path string) error {
	info, err := os.Lstat(path)
	if err != nil {
		return err
	}
	if !info.Mode().IsRegular() {
		return fmt.Errorf("refusing non-regular file: %s", path)
	}
	return nil
}

func digest(path string) (string, error) {
	if err := ordinary(path); err != nil {
		return "", err
	}
	f, err := os.Open(path)
	if err != nil {
		return "", err
	}
	defer f.Close()
	h := sha256.New()
	if _, err = io.Copy(h, f); err != nil {
		return "", err
	}
	return hex.EncodeToString(h.Sum(nil)), nil
}

func verifyHash(path, expected string) error {
	if len(expected) != 64 {
		return errors.New("invalid expected SHA-256")
	}
	actual, err := digest(path)
	if err != nil {
		return err
	}
	if actual != expected {
		return fmt.Errorf("SHA-256 校验失败：%s", filepath.Base(path))
	}
	return nil
}

func copyExclusive(source, target string) error {
	if err := ordinary(source); err != nil {
		return err
	}
	in, err := os.Open(source)
	if err != nil {
		return err
	}
	defer in.Close()
	out, err := os.OpenFile(target, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0700)
	if err != nil {
		return err
	}
	_, err = io.Copy(out, in)
	if err == nil {
		err = out.Sync()
	}
	closeErr := out.Close()
	if err == nil {
		err = closeErr
	}
	if err != nil {
		os.Remove(target)
		return err
	}
	want, err := digest(source)
	if err != nil {
		return err
	}
	return verifyHash(target, want)
}

func replaceFile(source, target string) error {
	file, err := os.CreateTemp(filepath.Dir(target), ".mihomo-staged-*")
	if err != nil {
		return err
	}
	staged := file.Name()
	file.Close()
	os.Remove(staged)
	defer os.Remove(staged)
	if err = copyExclusive(source, staged); err != nil {
		return err
	}
	if err = os.Chmod(staged, 0755); err != nil {
		return err
	}
	return publishFile(staged, target)
}

func backup(p plan, live string) (backupRecord, string, error) {
	root := filepath.Join(p.Data, "direct-system-dns-backups")
	if err := os.MkdirAll(root, 0700); err != nil {
		return backupRecord{}, "", err
	}
	folder, err := os.MkdirTemp(root, time.Now().Format("20060102-150405")+"-")
	if err != nil {
		return backupRecord{}, "", err
	}
	record := backupRecord{Target: p.Target, Service: p.Service, AppFile: filepath.Join(folder, "application-core"+exeSuffix()), LiveVersion: live}
	if err = copyExclusive(p.Target, record.AppFile); err != nil {
		return record, folder, err
	}
	record.AppSHA, err = digest(record.AppFile)
	if err != nil {
		return record, folder, err
	}
	if p.Service != "" {
		record.ServiceFile = filepath.Join(folder, "service-core"+exeSuffix())
		if err = copyExclusive(p.Service, record.ServiceFile); err != nil {
			return record, folder, err
		}
		record.ServiceSHA, err = digest(record.ServiceFile)
		if err != nil {
			return record, folder, err
		}
	}
	data, err := json.MarshalIndent(record, "", "  ")
	if err != nil {
		return record, folder, err
	}
	err = os.WriteFile(filepath.Join(folder, "backup.json"), data, 0600)
	return record, folder, err
}

func lastBackup(p plan) (backupRecord, error) {
	var record backupRecord
	root := filepath.Join(p.Data, "direct-system-dns-backups")
	data, err := os.ReadFile(filepath.Join(root, "latest"))
	if err != nil {
		return record, err
	}
	name := strings.TrimSpace(string(data))
	if filepath.Base(name) != name || name == "." || name == ".." {
		return record, errors.New("invalid backup index")
	}
	folder := filepath.Join(root, name)
	data, err = os.ReadFile(filepath.Join(folder, "backup.json"))
	if err != nil {
		return record, err
	}
	if err = json.Unmarshal(data, &record); err != nil {
		return record, err
	}
	if record.Target != p.Target || record.Service != p.Service {
		return record, errors.New("备份不属于当前客户端/服务目录")
	}
	if record.AppFile != filepath.Join(folder, "application-core"+exeSuffix()) || (p.Service != "" && record.ServiceFile != filepath.Join(folder, "service-core"+exeSuffix())) {
		return record, errors.New("invalid backup file path")
	}
	if err = verifyHash(record.AppFile, record.AppSHA); err != nil {
		return record, err
	}
	if p.Service != "" {
		err = verifyHash(record.ServiceFile, record.ServiceSHA)
	}
	return record, err
}

func replaceTransaction(p plan, source, serviceSource, oldLive, newLive string) (folder string, err error) {
	if err = ordinary(source); err != nil {
		return "", err
	}
	if p.Service != "" {
		if err = ordinary(serviceSource); err != nil {
			return "", err
		}
	}
	same := func(a, b string) bool {
		left, e := digest(a)
		right, e2 := digest(b)
		return e == nil && e2 == nil && left == right
	}
	if same(source, p.Target) && (p.Service == "" || same(serviceSource, p.Service)) {
		if p.Restart != nil && oldLive != newLive {
			return "", p.Restart(newLive)
		}
		return "", nil
	}
	saved, folder, err := backup(p, oldLive)
	if err != nil {
		return folder, err
	}
	appAttempted, serviceAttempted := false, false
	defer func() {
		if err == nil {
			return
		}
		var rollbackErrors []error
		if appAttempted {
			if e := replaceFile(saved.AppFile, p.Target); e != nil {
				rollbackErrors = append(rollbackErrors, e)
			}
		}
		if serviceAttempted {
			now, e := digest(p.Service)
			if e != nil || now != saved.ServiceSHA {
				if e = p.Stage(saved.ServiceFile); e != nil {
					rollbackErrors = append(rollbackErrors, e)
				} else if e = verifyHash(p.Service, saved.ServiceSHA); e != nil {
					rollbackErrors = append(rollbackErrors, e)
				}
			}
		}
		if (appAttempted || serviceAttempted) && p.Restart != nil {
			if e := p.Restart(oldLive); e != nil {
				rollbackErrors = append(rollbackErrors, e)
			}
		}
		if len(rollbackErrors) > 0 {
			err = errors.Join(err, fmt.Errorf("自动恢复未完成，备份：%s；%w", folder, errors.Join(rollbackErrors...)))
		} else {
			err = fmt.Errorf("%w；已恢复原核心，备份：%s", err, folder)
		}
	}()
	appAttempted = true
	if err = replaceFile(source, p.Target); err != nil {
		return folder, err
	}
	if p.Service != "" {
		serviceAttempted = true
		if err = p.Stage(serviceSource); err != nil {
			return folder, err
		}
		want, e := digest(serviceSource)
		if e != nil {
			return folder, e
		}
		if err = verifyHash(p.Service, want); err != nil {
			return folder, err
		}
	}
	if p.Restart != nil {
		if err = p.Restart(newLive); err != nil {
			return folder, err
		}
	}
	root := filepath.Dir(folder)
	index, err := os.CreateTemp(root, ".latest-*")
	if err != nil {
		return folder, err
	}
	defer os.Remove(index.Name())
	_, err = io.WriteString(index, filepath.Base(folder)+"\n")
	closeErr := index.Close()
	if err == nil {
		err = closeErr
	}
	if err != nil {
		return folder, err
	}
	err = publishFile(index.Name(), filepath.Join(root, "latest"))
	return folder, err
}
