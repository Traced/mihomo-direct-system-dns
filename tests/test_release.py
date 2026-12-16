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
    if platform == "darwin":
        required["github.com/metacubex/mihomo/dns"].update({"TestVergeOriginalDNS", "TestVergeNetworkChange"})
    if platform == "windows":
        required["github.com/metacubex/mihomo/dns"].add("TestWindowsRouteLayout")
    return [{"Action": "pass", "Package": package, "Test": test}
            for package, tests in required.items() for test in sorted(tests)]


class ReleaseGates(unittest.TestCase):
    def test_compact_assets_and_checksums_exclude_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            identity = self.fixture(path)
            (path / "race-linux.txt").write_text("internal log")
            with patch.object(release, "RELEASE", path):
                release.assemble()
            files = release.public_files(path, identity)
            self.assertEqual(len(files), 7)
            self.assertIn("source.tar.gz", {p.name for p in files})
            manifest = (path / "SHA256SUMS").read_text()
            self.assertEqual(len(manifest.splitlines()), 7)
            self.assertNotIn("test", manifest)
            self.assertNotIn("race", manifest)
            self.assertNotIn("METADATA", manifest)
            self.assertTrue((path / "tests-linux.jsonl").is_file())

    def test_compact_release_keeps_build_identity_without_metadata_asset(self):
        identity = {"custom_version": "v1.19.34-direct-system-dns.2", "upstream_tag": "v1.19.34",
                    "patch_sha256": "digest", "go_version": "1.27.1"}
        record = {"tag_name": identity["custom_version"], "assets": [],
                  "body": release.release_notes(identity, "123")}
        with patch.object(release, "run") as run:
            self.assertEqual(release.published_metadata("fixture/repo", record), identity)
            run.assert_not_called()
        record["tag_name"] = "wrong-version"
        with self.assertRaises(ValueError):
            release.published_metadata("fixture/repo", record)

    def test_legacy_release_metadata_is_still_supported(self):
        identity = {"custom_version": "v1.19.34-direct-system-dns.2"}
        record = {"tag_name": identity["custom_version"], "assets": [{"name": "BUILD-METADATA.json", "id": 1}]}
        with patch.object(release, "run", return_value=json.dumps(identity)):
            self.assertEqual(release.published_metadata("fixture/repo", record), identity)
        with self.assertRaisesRegex(ValueError, "no build identity"):
            release.published_metadata("fixture/repo", {"tag_name": identity["custom_version"], "assets": []})

    def test_verify_only_rebuilds_existing_release_without_bypassing_identity(self):
        identity = {"custom_version": f"v1.19.34-direct-system-dns.{release.CONFIG['patch_revision']}", "upstream_tag": "v1.19.34",
                    "patch_sha256": release.sha(release.ROOT / release.CONFIG["patch"]),
                    "go_version": release.CONFIG["go_version"]}
        upstream = {"tag_name": "v1.19.34", "draft": False, "prerelease": False, "id": 1, "published_at": "date"}
        existing = {"tag_name": identity["custom_version"], "draft": False, "assets": [],
                    "body": release.release_notes(identity, "123")}
        with tempfile.TemporaryDirectory() as tmp, patch.object(release, "WORK", Path(tmp)), patch.object(release, "api", return_value=upstream), patch.object(release, "find_release", return_value=existing), patch.object(release, "output") as output, patch.dict(release.os.environ, {"GITHUB_REPOSITORY": "fixture/repo"}):
            release.discover("")
            self.assertEqual(output.call_args.kwargs["needed"], "false")
            release.discover("", verify_only=True)
            self.assertEqual(output.call_args.kwargs["needed"], "true")
            existing["body"] = release.release_notes(dict(identity, patch_sha256="different"), "123")
            with self.assertRaisesRegex(ValueError, "differs"):
                release.discover("", verify_only=True)

    def test_incomplete_manifest_blocks_release_before_github(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            identity = self.fixture(path)
            release.write_checksums(path, identity)
            manifest = path / "SHA256SUMS"
            manifest.write_text("\n".join(manifest.read_text().splitlines()[:-1]) + "\n")
            with patch.object(release, "RELEASE", path), patch.object(release, "find_release") as find, patch.dict(release.os.environ, {"GITHUB_REPOSITORY": "fixture/repo"}):
                with self.assertRaisesRegex(ValueError, "incomplete"):
                    release.publish()
                find.assert_not_called()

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

    def test_macos_requires_original_network_dns_and_cache_regressions(self):
        for name in ("TestVergeOriginalDNS", "TestVergeNetworkChange"):
            rows = events("darwin")
            next(row for row in rows if row["Test"] == name)["Action"] = "skip"
            with self.assertRaisesRegex(ValueError, name):
                self.check(rows, "darwin")

    def fixture(self, path):
        identity = {"custom_version": "v1.19.34-direct-system-dns.2",
                    "upstream_commit": "abc", "patch_sha256": "def",
                    "upstream_tag": "v1.19.34", "go_version": "1.27.1", "automation_commit": "fixture-commit"}
        release.write_json(path / "BUILD-METADATA.json", identity)
        (path / "source.tar.gz").write_bytes(b"source fixture")
        for platform in release.PLATFORMS:
            release.write_json(path / f"installer-report-{platform}.json", {
                "platform": platform, "passed": True, "automation_commit": identity["automation_commit"]})
            report = dict(identity, platform=platform, regression_passed=True, vet_passed=True, race_passed=True)
            release.write_json(path / f"test-report-{platform}.json", report)
            (path / f"tests-{platform}.jsonl").write_text("\n".join(map(json.dumps, events(platform))))
            for arch in ("amd64", "arm64"):
                suffix = ".zip" if platform == "windows" else ".tar.gz"
                (path / f"mihomo-{platform}-{arch}-{identity['custom_version']}{suffix}").write_bytes(b"fixture")
        return identity

    def test_installer_failure_or_wrong_build_blocks_release(self):
        for change in ({"passed": False}, {"automation_commit": "other"}, {"platform": "other"}):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp)
                self.fixture(path)
                report_path = path / "installer-report-windows.json"
                report = json.loads(report_path.read_text())
                report.update(change)
                release.write_json(report_path, report)
                with self.assertRaisesRegex(ValueError, "installer tests"):
                    release.validate_reports(path)

    def test_missing_installer_report_blocks_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            self.fixture(path)
            (path / "installer-report-darwin.json").unlink()
            with self.assertRaises(FileNotFoundError):
                release.validate_reports(path)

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

    def test_new_draft_visibility_timeout_is_bounded(self):
        with patch.object(release, "find_release", return_value=None) as lookup, patch.object(release.time, "sleep") as sleep:
            with self.assertRaisesRegex(RuntimeError, "not visible"):
                release.wait_for_draft("fixture/repo", "v1")
            self.assertEqual(lookup.call_count, 6)
            self.assertEqual([c.args[0] for c in sleep.call_args_list], [1, 2, 4, 8, 16])

    def test_new_draft_rejects_concurrent_publish_or_wrong_target(self):
        for draft in ({"draft": False, "target_commitish": "abc"}, {"draft": True, "target_commitish": "other"}):
            with patch.object(release, "find_release", return_value=draft) as lookup, patch.dict(release.os.environ, {"GITHUB_SHA": "abc"}):
                with self.assertRaisesRegex(ValueError, "Unexpected release"):
                    release.wait_for_draft("fixture/repo", "v1")
                lookup.assert_called_once()

    def test_delayed_draft_created_once_and_upload_failure_keeps_it_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            self.fixture(path)
            (path / "RELEASE-NOTES.md").write_text("fixture")
            release.write_checksums(path, json.loads((path / "BUILD-METADATA.json").read_text()))
            commands = []

            def run(args, *unused, **kwargs):
                commands.append(args)
                if args[:3] == ["gh", "release", "upload"]:
                    raise RuntimeError("simulated failed upload")
                return ""

            draft = {"id": 123, "draft": True, "target_commitish": "abc"}
            with patch.object(release, "RELEASE", path), patch.object(release, "find_release", side_effect=[None, None, None, draft]), patch.object(release.time, "sleep") as sleep, patch.object(release, "run", side_effect=run), patch.dict(release.os.environ, {"GITHUB_REPOSITORY": "fixture/repo", "GITHUB_SHA": "abc"}):
                with self.assertRaisesRegex(RuntimeError, "failed upload"):
                    release.publish()
            self.assertEqual([c.args[0] for c in sleep.call_args_list], [1, 2])
            self.assertEqual(sum("--draft" in c for c in commands), 1)
            self.assertEqual(sum(c[:3] == ["gh", "release", "upload"] for c in commands), 1)
            self.assertFalse(any("--draft=false" in c for c in commands))

    def test_wrong_uploaded_digest_keeps_release_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            self.fixture(path)
            (path / "RELEASE-NOTES.md").write_text("fixture")
            release.write_checksums(path, json.loads((path / "BUILD-METADATA.json").read_text()))
            assets = [{"name": p.name, "size": p.stat().st_size, "digest": "sha256:wrong"} for p in release.public_files(path, json.loads((path / "BUILD-METADATA.json").read_text())) + [path / "SHA256SUMS"]]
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
            release.write_checksums(path, json.loads((path / "BUILD-METADATA.json").read_text()))
            assets = [{"name": p.name, "size": p.stat().st_size, "digest": "sha256:" + release.sha(p)} for p in release.public_files(path, json.loads((path / "BUILD-METADATA.json").read_text())) + [path / "SHA256SUMS"]]
            draft = {"id": 123, "draft": True}
            with patch.object(release, "RELEASE", path), patch.object(release, "find_release", return_value=draft), patch.object(release, "api", side_effect=[{"assets": assets}, None]) as api, patch.object(release, "run") as run, patch.dict(release.os.environ, {"GITHUB_REPOSITORY": "fixture/repo", "GITHUB_SHA": "abc"}):
                release.publish()
                self.assertEqual(api.call_args_list[0].args[0], "repos/fixture/repo/releases/123")
                self.assertFalse(any(c.args[0][:3] == ["gh", "release", "create"] for c in run.call_args_list))
                upload = next(c.args[0] for c in run.call_args_list if c.args[0][:3] == ["gh", "release", "upload"])
                uploaded_names = {Path(value).name for value in upload[7:]}
                self.assertEqual(len(uploaded_names), 8)
                self.assertIn("SHA256SUMS", uploaded_names)
                self.assertFalse(any(name.startswith(("tests-", "test-report-", "race-", "smoke-")) for name in uploaded_names))
                self.assertIn("--draft=false", run.call_args_list[-1].args[0])


if __name__ == "__main__":
    unittest.main()
