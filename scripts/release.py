#!/usr/bin/env python3
"""Build an upstream release plus our patch; publish only verified artifacts."""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "config.json").read_text())
WORK = ROOT / "_work"
SOURCE = WORK / "source"
RELEASE = WORK / "release"
PLATFORMS = ("darwin", "linux", "windows")
PACKAGES = ["./dns", "./adapter/outbound", "./adapter/outboundgroup", "./tunnel",
            "./config", "./hub/executor", "./constant", "./component/proxydialer",
            "./component/resolver", "./component/fakeip"]
REQUIRED = {
    "github.com/metacubex/mihomo/dns": {
        "TestSystemDNSSelection", "TestDirectSystemCacheIsolationAndNetworkChange",
        "TestDirectSystemRejectsLoopAndFallback", "TestBoundDNSTCPFallbackAndCancellation"},
    "github.com/metacubex/mihomo/adapter/outbound": {"TestDirectSystemAtActualLeaf"},
    "github.com/metacubex/mihomo/tunnel": {"TestRuleResolutionBeforeDirectResolution"},
}


def run(args, cwd=ROOT, env=None):
    return subprocess.check_output(args, cwd=cwd, env=env, text=True).strip()


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def api(endpoint, method="GET", data=None, missing_ok=False):
    args = ["gh", "api", endpoint, "-X", method]
    if data is not None:
        args += ["--input", "-"]
    result = subprocess.run(args, input=json.dumps(data) if data is not None else None,
                            capture_output=True, text=True)
    if result.returncode:
        if missing_ok and "HTTP 404" in result.stderr:
            return None
        raise RuntimeError(result.stderr.strip())
    return json.loads(result.stdout) if result.stdout.strip() else None


def stable_tag(tag):
    if not re.fullmatch(r"v\d+\.\d+\.\d+", tag):
        raise ValueError(f"Not a stable upstream tag: {tag!r}")
    return tag


def find_release(repo, version):
    # The by-tag endpoint can return 404 for an unpublished draft. Listing
    # releases with write credentials includes drafts; retain its numeric ID.
    found = api(f"repos/{repo}/releases/tags/{version}", missing_ok=True)
    if found is not None:
        return found
    matches, page = [], 1
    while True:
        releases = api(f"repos/{repo}/releases?per_page=100&page={page}")
        matches.extend(r for r in releases if r["tag_name"] == version)
        if len(releases) < 100:
            break
        page += 1
    if len(matches) > 1:
        raise ValueError(f"Ambiguous releases for {version}; refusing to modify them")
    return matches[0] if matches else None


def output(**values):
    print(json.dumps(values, ensure_ascii=False))
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as handle:
            for key, value in values.items():
                handle.write(f"{key}={value}\n")


def published_metadata(repo, release):
    marker = re.search(r"<!-- mihomo-build-metadata (\{[^\n]*\}) -->", release.get("body") or "")
    if marker:
        metadata = json.loads(marker.group(1))
    else:
        # Compatibility with releases published before the compact asset list.
        asset = next((a for a in release["assets"] if a["name"] == "BUILD-METADATA.json"), None)
        if asset is None:
            raise ValueError("Published release has no build identity; refusing to guess")
        metadata = json.loads(run(["gh", "api", f"repos/{repo}/releases/assets/{asset['id']}",
                                   "-H", "Accept: application/octet-stream"]))
    if metadata.get("custom_version") != release["tag_name"]:
        raise ValueError("Published build identity does not match the release tag")
    return metadata


def discover(tag, verify_only=False):
    upstream = CONFIG["upstream"]
    endpoint = f"tags/{stable_tag(tag)}" if tag else "latest"
    release = api(f"repos/{upstream}/releases/{endpoint}")
    tag = stable_tag(release["tag_name"])
    if release["draft"] or release["prerelease"]:
        raise ValueError("Only published stable upstream releases are accepted")
    custom = f"{tag}-direct-system-dns.{CONFIG['patch_revision']}"
    patch_sha = sha(ROOT / CONFIG["patch"])
    repo = os.environ["GITHUB_REPOSITORY"]
    existing = find_release(repo, custom)
    needed = existing is None or existing["draft"]
    if not needed:
        published = published_metadata(repo, existing)
        if published["patch_sha256"] != patch_sha or published["go_version"] != CONFIG["go_version"]:
            raise ValueError("Published version differs from this patch/toolchain; increment patch_revision")
    write_json(WORK / "discovery.json", {"upstream_tag": tag, "custom_version": custom,
               "upstream_release_id": release["id"], "upstream_published_at": release["published_at"]})
    output(needed=str(needed or verify_only).lower(), upstream_tag=tag, version=custom,
           go_version=CONFIG["go_version"])


def prepare():
    metadata = json.loads((WORK / "discovery.json").read_text())
    if SOURCE.exists():
        raise ValueError("Source directory already exists; use a fresh _work directory")
    SOURCE.mkdir(parents=True)
    run(["git", "init", "--quiet"], SOURCE)
    run(["git", "remote", "add", "origin", f"https://github.com/{CONFIG['upstream']}.git"], SOURCE)
    run(["git", "fetch", "--depth=1", "origin", f"refs/tags/{metadata['upstream_tag']}"], SOURCE)
    commit = run(["git", "rev-parse", "FETCH_HEAD^{commit}"], SOURCE)
    run(["git", "checkout", "--detach", commit], SOURCE)
    patch = ROOT / CONFIG["patch"]
    run(["git", "apply", "--check", "--index", str(patch)], SOURCE)
    run(["git", "apply", "--index", str(patch)], SOURCE)
    run(["git", "diff", "--cached", "--check"], SOURCE)
    metadata.update(upstream_repository=CONFIG["upstream"], upstream_commit=commit,
                    patch_sha256=sha(patch), patch_revision=CONFIG["patch_revision"],
                    go_version=CONFIG["go_version"],
                    automation_commit=os.getenv("GITHUB_SHA", "local"),
                    build_time=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    write_json(SOURCE / "BUILD-METADATA.json", metadata)
    shutil.copy(ROOT / "package/README.md", SOURCE / "CUSTOM-README.md")
    RELEASE.mkdir(parents=True, exist_ok=True)
    write_json(RELEASE / "BUILD-METADATA.json", metadata)
    shutil.copy(patch, RELEASE / "direct-system-dns.patch")
    files = run(["git", "ls-files", "-z"], SOURCE).split("\0")
    with tarfile.open(RELEASE / "source.tar.gz", "w:gz") as archive:
        for name in files + ["BUILD-METADATA.json", "CUSTOM-README.md"]:
            archive.add(SOURCE / name, arcname="source/" + name, recursive=False)
        archive.add(ROOT / "installer", arcname="source/custom-installer")
        for name in ("install-macos.command", "restore-macos.command", "install-windows.cmd", "restore-windows.cmd"):
            archive.add(ROOT / "package" / name, arcname="source/custom-installer/launchers/" + name)


def check_tests(log, platform):
    required = {p: set(tests) for p, tests in REQUIRED.items()}
    if platform == "darwin":
        required["github.com/metacubex/mihomo/dns"].update({"TestVergeOriginalDNS", "TestVergeNetworkChange"})
    if platform == "windows":
        required["github.com/metacubex/mihomo/dns"].add("TestWindowsRouteLayout")
    statuses, skips, packages = {}, [], set()
    for line in Path(log).read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        action, package, test = event.get("Action"), event.get("Package"), event.get("Test")
        if action == "fail":
            raise ValueError(f"Failed test/package: {package}/{test}")
        if test and action in ("pass", "skip"):
            statuses[(package, test)] = action
            if action == "skip":
                skips.append(f"{package}/{test}")
        if not test and action == "pass":
            packages.add(package)
    for package, tests in required.items():
        for test in tests:
            if statuses.get((package, test)) != "pass":
                raise ValueError(f"Required regression test did not pass: {package}/{test}")
    return {"passed_tests": sum(v == "pass" for v in statuses.values()),
            "passed_packages": sorted(packages), "skipped_tests": skips}


def test(platform):
    native_os = run(["go", "env", "GOOS"], SOURCE)
    native_arch = run(["go", "env", "GOARCH"], SOURCE)
    if native_os != platform:
        raise ValueError(f"Expected native {platform}, got {native_os}")
    env = dict(os.environ, CGO_ENABLED="0", GOTOOLCHAIN="local")
    if run(["go", "env", "GOVERSION"], SOURCE, env) != "go" + CONFIG["go_version"]:
        raise ValueError("Unexpected Go version")
    RELEASE.mkdir(parents=True, exist_ok=True)
    log = RELEASE / f"tests-{platform}.jsonl"
    with log.open("w", encoding="utf-8") as stream:
        subprocess.run(["go", "test", "-json", "-count=1", "-timeout=8m", "-tags", "with_gvisor", *PACKAGES],
                       cwd=SOURCE, env=env, stdout=stream, check=True)
    report = check_tests(log, platform)
    # Check the entire main module, including packages outside the regression suite.
    subprocess.run(["go", "vet", "-tags", "with_gvisor", "./..."], cwd=SOURCE, env=env, check=True)
    # Detect races in the modified resolver, final adapter, and rule-resolution path.
    race_env = dict(env, CGO_ENABLED="1")
    with (RELEASE / f"race-{platform}.txt").open("w", encoding="utf-8") as stream:
        subprocess.run(["go", "test", "-race", "-count=1", "-timeout=8m", "-tags", "with_gvisor",
                        "./dns", "./adapter/outbound", "./tunnel"],
                       cwd=SOURCE, env=race_env, stdout=stream, stderr=subprocess.STDOUT, check=True)
    if platform == "linux":
        binary = WORK / "dns-binding.test"
        run(["go", "test", "-c", "-tags", "with_gvisor", "-o", str(binary), "./dns"], SOURCE, env)
        binding = run(["sudo", "-n", str(binary), "-test.v", "-test.run", "^TestLinuxDNSBindingIncludesBypassMark$"], SOURCE)
        if "--- PASS: TestLinuxDNSBindingIncludesBypassMark" not in binding or "--- SKIP:" in binding:
            raise ValueError("Linux socket binding/mark test must pass without skipping")
        (RELEASE / "linux-binding.txt").write_text(binding + "\n", encoding="utf-8")
    metadata = json.loads((SOURCE / "BUILD-METADATA.json").read_text())
    report.update(platform=platform, native_arch=native_arch, regression_passed=True,
                  vet_passed=True, race_passed=True, custom_version=metadata["custom_version"],
                  upstream_commit=metadata["upstream_commit"], patch_sha256=metadata["patch_sha256"])
    write_json(RELEASE / f"test-report-{platform}.json", report)


def test_installer(platform):
    env = dict(os.environ, CGO_ENABLED="1", GOTOOLCHAIN="local")
    if run(["go", "env", "GOOS"], ROOT / "installer", env) != platform:
        raise ValueError("Installer tests must run on the native platform")
    RELEASE.mkdir(parents=True, exist_ok=True)
    with (RELEASE / f"installer-tests-{platform}.txt").open("w", encoding="utf-8") as stream:
        subprocess.run(["go", "test", "-v", "-race", "-count=1", "-timeout=3m", "./..."],
                       cwd=ROOT / "installer", env=env, stdout=stream, stderr=subprocess.STDOUT, check=True)
    text = (RELEASE / f"installer-tests-{platform}.txt").read_text(encoding="utf-8")
    required = ["TestInstallAndRestoreSeparateCopies", "TestPartialServiceFailureRollsBackBothCopies",
                "TestFailedRestartRollsBackAndChecksOriginal", "TestRollbackFailureIsReported",
                "TestCorruptBackupCannotBeRestored", "TestRepeatedInstallPreservesOriginalBackup"]
    if platform == "darwin": required.append("TestNativeUnixController")
    if platform == "windows": required += ["TestNativePipeController", "TestWindowsArgumentQuoting", "TestWindowsControllerIdentityAndUnicode", "TestRunningExecutableReplacement"]
    if any(f"--- PASS: {name} " not in text for name in required):
        raise ValueError("Required installer regression did not pass")
    subprocess.run(["go", "vet", "./..."], cwd=ROOT / "installer", env=env, check=True)
    write_json(RELEASE / f"installer-report-{platform}.json", {"platform": platform, "passed": True,
               "automation_commit": os.getenv("GITHUB_SHA", "local"), "required_tests": required})


def build(platform):
    metadata = json.loads((SOURCE / "BUILD-METADATA.json").read_text())
    version = metadata["custom_version"]
    report = json.loads((RELEASE / f"test-report-{platform}.json").read_text())
    native_arch = report["native_arch"]
    for arch in ("amd64", "arm64"):
        name = f"mihomo-{platform}-{arch}-{version}"
        folder = WORK / name
        folder.mkdir()
        binary = folder / ("mihomo.exe" if platform == "windows" else "mihomo")
        env = dict(os.environ, GOOS=platform, GOARCH=arch, CGO_ENABLED="0", GOTOOLCHAIN="local")
        flags = f"-s -w -X github.com/metacubex/mihomo/constant.Version={version} -X github.com/metacubex/mihomo/constant.BuildTime={metadata['build_time']}"
        run(["go", "build", "-mod=readonly", "-trimpath", "-tags", "with_gvisor", "-ldflags", flags,
             "-o", str(binary), "."], SOURCE, env)
        # Cross-compile test code for the other architecture as well.
        if arch != native_arch:
            for package in ("dns", "adapter/outbound", "tunnel"):
                run(["go", "test", "-c", "-tags", "with_gvisor", "-o",
                     str(WORK / (package.replace("/", "-") + "-" + arch + ".test")), "./" + package], SOURCE, env)
        else:
            version_text = run([str(binary), "-v"], SOURCE)
            if version not in version_text:
                raise ValueError("Binary version smoke test failed")
            run([str(binary), "-t", "-d", str(WORK / "smoke"), "-f", str(ROOT / "package/example.yaml")], SOURCE)
            (RELEASE / f"smoke-{platform}.txt").write_text(version_text + "\nConfiguration test passed.\n", encoding="utf-8")
        binary.chmod(0o755)
        shutil.copy(ROOT / "LICENSE", folder / "LICENSE")
        for file in ("README.md", "example.yaml"):
            shutil.copy(ROOT / "package" / file, folder / file)
        installer_metadata = {}
        if platform in ("darwin", "windows"):
            helper = folder / ("core-installer.exe" if platform == "windows" else "core-installer")
            run(["go", "build", "-mod=readonly", "-trimpath", "-ldflags", "-s -w", "-o", str(helper), "."],
                ROOT / "installer", env)
            helper.chmod(0o755)
            installer_metadata["installer_sha256"] = sha(helper)
            suffix = "windows.cmd" if platform == "windows" else "macos.command"
            for action in ("install", "restore"):
                launcher = folder / (action + "-" + suffix)
                shutil.copy(ROOT / "package" / launcher.name, launcher)
                launcher.chmod(0o755)
        write_json(folder / "BUILD-METADATA.json", dict(metadata, platform=platform, arch=arch,
                   binary_sha256=sha(binary), native_test_arch=native_arch, **installer_metadata))
        if platform == "windows":
            with zipfile.ZipFile(RELEASE / (name + ".zip"), "w", zipfile.ZIP_DEFLATED) as archive:
                for file in sorted(folder.iterdir()):
                    archive.write(file, arcname=name + "/" + file.name)
        else:
            with tarfile.open(RELEASE / (name + ".tar.gz"), "w:gz") as archive:
                archive.add(folder, arcname=name)


def validate_reports(directory):
    metadata = json.loads((directory / "BUILD-METADATA.json").read_text())
    for platform in PLATFORMS:
        installer = json.loads((directory / f"installer-report-{platform}.json").read_text())
        if installer.get("passed") is not True or installer.get("platform") != platform or installer.get("automation_commit") != metadata["automation_commit"]:
            raise ValueError(f"Missing or mismatched installer tests for {platform}")
        report = json.loads((directory / f"test-report-{platform}.json").read_text())
        if report.get("platform") != platform:
            raise ValueError("Wrong platform report")
        for key in ("regression_passed", "vet_passed", "race_passed"):
            if report.get(key) is not True:
                raise ValueError(f"Missing successful {platform} {key}")
        for key in ("custom_version", "upstream_commit", "patch_sha256"):
            if report.get(key) != metadata[key]:
                raise ValueError(f"Mixed build identity in {platform}: {key}")
        check_tests(directory / f"tests-{platform}.jsonl", platform)
        for arch in ("amd64", "arm64"):
            suffix = ".zip" if platform == "windows" else ".tar.gz"
            path = directory / f"mihomo-{platform}-{arch}-{metadata['custom_version']}{suffix}"
            if not path.is_file() or path.stat().st_size == 0:
                raise ValueError(f"Missing package {path.name}")
    return metadata


def public_files(directory, metadata):
    # Reports remain required for validation, but are not user downloads.
    names = ["source.tar.gz"]
    for platform in PLATFORMS:
        for arch in ("amd64", "arm64"):
            suffix = ".zip" if platform == "windows" else ".tar.gz"
            names.append(f"mihomo-{platform}-{arch}-{metadata['custom_version']}{suffix}")
    files = [directory / name for name in sorted(names)]
    for file in files:
        if not file.is_file() or file.stat().st_size == 0:
            raise ValueError(f"Missing public release file: {file.name}")
    return files


def write_checksums(directory, metadata):
    files = public_files(directory, metadata)
    (directory / "SHA256SUMS").write_text("".join(f"{sha(p)}  {p.name}\n" for p in files), encoding="utf-8")


def release_notes(metadata, run_id=None):
    version = metadata["custom_version"]
    repo = os.environ.get("GITHUB_REPOSITORY", "Traced/mihomo-direct-system-dns")
    run_id = run_id or os.environ.get("GITHUB_RUN_ID", "")
    return f"""基于官方 [{metadata['upstream_tag']}](https://github.com/{CONFIG['upstream']}/releases/tag/{metadata['upstream_tag']})。

最终出口为 DIRECT（含代理组选择 DIRECT）时使用独立系统 DNS；规则匹配及代理出口保持原有解析行为。无需新增配置项。

macOS 在识别到 Clash Verge Rev 管理的 TUN 占位 DNS 和对应网络备份时，优先使用接管前手动设置的 DNS。原先使用自动设置的网络会重新读取当前网卡下发的 DNS。不会改写系统设置。

### 下载

- macOS：下载 `mihomo-darwin-*`；Apple Silicon 选 `arm64`，Intel 选 `amd64`。
- Windows：下载 `mihomo-windows-*`；常见 Intel/AMD 电脑选 `amd64`，ARM 电脑选 `arm64`。
- Linux：下载 `mihomo-linux-*`，按 CPU 选择 `amd64` 或 `arm64`。

macOS 解压后双击 `install-macos.command`，Windows 解压后双击 `install-windows.cmd`，按提示安装到 Clash Verge Rev；需要恢复时运行对应的 `restore-*` 文件。安装器会校验、备份并重启核心，服务模式通过客户端官方安装器同步更新。[安装说明与支持范围](https://github.com/{repo}/blob/main/package/README.md)。

Linux 使用手动替换。`SHA256SUMS` 用于校验下载文件，`source.tar.gz` 包含核心与安装器的对应源码。

三个系统的发布检查通过后生成这些包。测试日志和报告保留在 [Actions 构建记录](https://github.com/{repo}/actions/runs/{run_id})，不列为下载附件；详细验证范围见仓库说明。

<!-- mihomo-build-metadata {json.dumps(metadata, sort_keys=True)} -->
"""


def assemble():
    metadata = validate_reports(RELEASE)
    notes = release_notes(metadata)
    (RELEASE / "RELEASE-NOTES.md").write_text(notes, encoding="utf-8")
    write_checksums(RELEASE, metadata)


def wait_for_draft(repo, version):
    # A successful create can precede visibility in both GitHub read APIs.
    # Retry only the reads, never create another draft or repeat an upload.
    for delay in (0, 1, 2, 4, 8, 16):
        if delay:
            time.sleep(delay)
        draft = find_release(repo, version)
        if draft is not None:
            if not draft["draft"] or draft["target_commitish"] != os.environ["GITHUB_SHA"]:
                raise ValueError(f"Unexpected release state or target for {version}")
            return draft
    raise RuntimeError(f"Created {version} but its draft is still not visible after 31 seconds")


def publish():
    metadata = validate_reports(RELEASE)
    version, repo = metadata["custom_version"], os.environ["GITHUB_REPOSITORY"]
    files = public_files(RELEASE, metadata)
    expected = {p.name for p in files}
    seen = set()
    for line in (RELEASE / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split("  ", 1)
        if name not in expected or name in seen or sha(RELEASE / name) != digest:
            raise ValueError("Release checksum mismatch")
        seen.add(name)
    if seen != expected:
        raise ValueError("Release checksum manifest is incomplete")
    existing = find_release(repo, version)
    if existing and not existing["draft"]:
        raise ValueError("Refusing to modify an already published release")
    if existing is None:
        run(["gh", "release", "create", version, "--repo", repo, "--draft", "--target",
             os.environ["GITHUB_SHA"], "--title", version, "--notes-file", str(RELEASE / "RELEASE-NOTES.md")])
        draft = wait_for_draft(repo, version)
    else:
        run(["gh", "release", "edit", version, "--repo", repo, "--notes-file", str(RELEASE / "RELEASE-NOTES.md")])
        draft = existing
    files.append(RELEASE / "SHA256SUMS")
    run(["gh", "release", "upload", version, "--repo", repo, "--clobber", *map(str, files)])
    uploaded = api(f"repos/{repo}/releases/{draft['id']}")
    assets = {a["name"]: a for a in uploaded["assets"]}
    if set(assets) != {p.name for p in files}:
        raise ValueError("Uploaded asset set differs from the verified build")
    for file in files:
        asset = assets[file.name]
        digest = asset.get("digest")
        if asset["size"] != file.stat().st_size:
            raise ValueError(f"Upload size mismatch: {file.name}")
        if digest:
            if digest != "sha256:" + sha(file):
                raise ValueError(f"Uploaded digest mismatch: {file.name}")
        else:
            with tempfile.TemporaryDirectory() as tmp:
                run(["gh", "release", "download", version, "--repo", repo, "--pattern", file.name, "--dir", tmp])
                if sha(Path(tmp) / file.name) != sha(file):
                    raise ValueError(f"Downloaded digest mismatch: {file.name}")
    latest = api(f"repos/{repo}/releases/latest", missing_ok=True)
    key = lambda v: tuple(map(int, re.findall(r"\d+", v)))
    make_latest = latest is None or key(version) >= key(latest["tag_name"])
    run(["gh", "release", "edit", version, "--repo", repo, "--draft=false", f"--latest={str(make_latest).lower()}"])
    print(f"https://github.com/{repo}/releases/tag/{version}")


def heartbeat(tag):
    """Record an actual upstream check monthly, keeping scheduled checks active."""
    import base64
    repo = os.environ["GITHUB_REPOSITORY"]
    endpoint = f"repos/{repo}/contents/.github/upstream-status.json"
    old = api(endpoint, missing_ok=True)
    now = dt.datetime.now(dt.timezone.utc)
    if old:
        record = json.loads(base64.b64decode(old["content"]))
        age = now - dt.datetime.fromisoformat(record["checked_at"])
        if age.days < 28 and record["upstream_tag"] == tag:
            return
    record = json.dumps({"checked_at": now.isoformat(), "upstream_tag": stable_tag(tag),
                         "upstream": CONFIG["upstream"]}, indent=2) + "\n"
    data = {"message": f"chore: record upstream release check ({tag})",
            "content": base64.b64encode(record.encode()).decode()}
    if old:
        data["sha"] = old["sha"]
    api(endpoint, method="PUT", data=data)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["discover", "prepare", "test", "test-installer", "build", "assemble", "publish", "heartbeat"])
    parser.add_argument("--tag", default="")
    parser.add_argument("--platform", choices=PLATFORMS)
    args = parser.parse_args()
    if args.command == "discover":
        discover(args.tag, verify_only=os.getenv("VERIFY_ONLY") == "true")
    elif args.command == "heartbeat":
        heartbeat(args.tag)
    elif args.command in ("test", "test-installer", "build"):
        if not args.platform:
            parser.error("--platform is required")
        globals()[args.command.replace("-", "_")](args.platform)
    else:
        globals()[args.command]()


if __name__ == "__main__":
    main()
