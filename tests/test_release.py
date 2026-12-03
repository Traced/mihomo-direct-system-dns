import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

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
    def test_draft_is_found_when_tag_endpoint_returns_404(self):
        draft = {"id": 123, "draft": True, "tag_name": "v1.19.34-direct-system-dns.2"}
        first_page = [{"tag_name": f"older-{i}"} for i in range(100)]
        with patch.object(release, "api", side_effect=[None, first_page, [draft]]) as api:
            self.assertEqual(release.find_release("fixture/repo", draft["tag_name"]), draft)
            self.assertIn("page=2", api.call_args.args[0])

    def test_ambiguous_drafts_are_rejected(self):
        draft = {"id": 123, "draft": True, "tag_name": "v1.19.34-direct-system-dns.2"}
        with patch.object(release, "api", side_effect=[None, [draft, dict(draft, id=124)]]):
            with self.assertRaisesRegex(ValueError, "Ambiguous"):
                release.find_release("fixture/repo", draft["tag_name"])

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

    def test_failed_gate_never_calls_github(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(release, "RELEASE", Path(tmp)), patch.object(release, "api") as api:
            with self.assertRaises(FileNotFoundError):
                release.publish()
            api.assert_not_called()

    def test_upload_failure_keeps_release_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            self.fixture(path)
            (path / "RELEASE-NOTES.md").write_text("fixture")
            (path / "SHA256SUMS").write_text("".join(f"{release.sha(p)}  {p.name}\n" for p in path.iterdir()))
            commands = []

            def run(args, *unused, **kwargs):
                commands.append(args)
                if args[:3] == ["gh", "release", "upload"]:
                    raise RuntimeError("simulated failed upload")
                return ""

            draft = {"id": 123, "draft": True}
            with patch.object(release, "RELEASE", path), patch.object(release, "find_release", side_effect=[None, draft]), patch.object(release, "run", side_effect=run), patch.dict(release.os.environ, {"GITHUB_REPOSITORY": "fixture/repo", "GITHUB_SHA": "abc"}):
                with self.assertRaisesRegex(RuntimeError, "failed upload"):
                    release.publish()
            self.assertTrue(any("--draft" in c for c in commands))
            self.assertFalse(any("--draft=false" in c for c in commands))

    def test_wrong_uploaded_digest_keeps_release_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            self.fixture(path)
            (path / "RELEASE-NOTES.md").write_text("fixture")
            (path / "SHA256SUMS").write_text("".join(f"{release.sha(p)}  {p.name}\n" for p in path.iterdir()))
            assets = [{"name": p.name, "size": p.stat().st_size, "digest": "sha256:wrong"} for p in path.iterdir()]
            draft = {"id": 123, "draft": True}
            with patch.object(release, "RELEASE", path), patch.object(release, "find_release", return_value=draft), patch.object(release, "api", return_value={"assets": assets}), patch.object(release, "run") as run, patch.dict(release.os.environ, {"GITHUB_REPOSITORY": "fixture/repo", "GITHUB_SHA": "abc"}):
                with self.assertRaisesRegex(ValueError, "digest mismatch"):
                    release.publish()
                self.assertFalse(any("--draft=false" in c.args[0] for c in run.call_args_list))

    def test_existing_draft_uses_numeric_id_and_publishes_after_verification(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            self.fixture(path)
            (path / "RELEASE-NOTES.md").write_text("fixture")
            (path / "SHA256SUMS").write_text("".join(f"{release.sha(p)}  {p.name}\n" for p in path.iterdir()))
            assets = [{"name": p.name, "size": p.stat().st_size, "digest": "sha256:" + release.sha(p)} for p in path.iterdir()]
            draft = {"id": 123, "draft": True}
            with patch.object(release, "RELEASE", path), patch.object(release, "find_release", return_value=draft), patch.object(release, "api", side_effect=[{"assets": assets}, None]) as api, patch.object(release, "run") as run, patch.dict(release.os.environ, {"GITHUB_REPOSITORY": "fixture/repo", "GITHUB_SHA": "abc"}):
                release.publish()
                self.assertEqual(api.call_args_list[0].args[0], "repos/fixture/repo/releases/123")
                self.assertFalse(any(c.args[0][:3] == ["gh", "release", "create"] for c in run.call_args_list))
                self.assertIn("--draft=false", run.call_args_list[-1].args[0])


if __name__ == "__main__":
    unittest.main()
