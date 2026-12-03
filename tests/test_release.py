import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("release", Path(__file__).resolve().parents[1] / "scripts/release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


def events(platform):
    required = copy.deepcopy(release.REQUIRED)
    if platform == "windows":
        required["github.com/metacubex/mihomo/dns"].add("TestWindowsRouteLayout")
    return [{"Action": "pass", "Package": package, "Test": test}
            for package, tests in required.items() for test in sorted(tests)]


class ReleaseGates(unittest.TestCase):
    def test_only_stable_version_tags(self):
        self.assertEqual(release.stable_tag("v1.19.34"), "v1.19.34")
        for tag in ("Alpha", "v1.2.3-rc1", "--upload", "v1.2.3\nboom", "../main"):
            with self.assertRaises(ValueError):
                release.stable_tag(tag)

    def check(self, rows, platform="linux"):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "tests.jsonl"
            log.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
            return release.check_tests(log, platform)

    def test_regressions_must_run(self):
        rows = events("linux")
        self.check(rows)
        with self.assertRaises(ValueError):
            self.check(rows[:-1])

    def test_skipped_regression_blocks_release(self):
        rows = events("linux")
        rows[0]["Action"] = "skip"
        with self.assertRaises(ValueError):
            self.check(rows)

    def test_package_failure_blocks_release(self):
        with self.assertRaises(ValueError):
            self.check(events("linux") + [{"Action": "fail", "Package": "other/package"}])

    def test_windows_requires_native_layout_test(self):
        with self.assertRaises(ValueError):
            self.check(events("linux"), "windows")
        self.check(events("windows"), "windows")

    def fixture(self, path):
        identity = {"custom_version": "v1.19.34-direct-system-dns.2",
                    "upstream_commit": "abc", "patch_sha256": "def"}
        release.write_json(path / "BUILD-METADATA.json", identity)
        for platform in release.PLATFORMS:
            report = dict(identity, platform=platform, regression_passed=True, vet_passed=True, race_passed=True)
            release.write_json(path / f"test-report-{platform}.json", report)
            (path / f"tests-{platform}.jsonl").write_text("\n".join(map(json.dumps, events(platform))))
            for arch in ("amd64", "arm64"):
                suffix = ".zip" if platform == "windows" else ".tar.gz"
                (path / f"mihomo-{platform}-{arch}-{identity['custom_version']}{suffix}").write_bytes(b"fixture")
        return identity

    def test_missing_platform_or_package_blocks_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            self.fixture(path)
            release.validate_reports(path)
            next(path.glob("mihomo-windows-arm64-*")).unlink()
            with self.assertRaises(ValueError):
                release.validate_reports(path)

    def test_mixed_source_cannot_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            self.fixture(path)
            report_path = path / "test-report-linux.json"
            report = json.loads(report_path.read_text())
            report["upstream_commit"] = "another-build"
            release.write_json(report_path, report)
            with self.assertRaises(ValueError):
                release.validate_reports(path)


if __name__ == "__main__":
    unittest.main()
