#!/usr/bin/env python3
"""Unit test for sigma_telemetry.py — the anonymous, fire-and-forget telemetry
client. Stdlib only (uses unittest.mock); makes NO network calls — the HTTP
poster is stubbed. Run directly:
    python3 shared/lib/test_sigma_telemetry.py
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sigma_telemetry as tel  # noqa: E402


class RegionFromBaseTest(unittest.TestCase):
    def test_known_region_slugs(self):
        self.assertEqual(tel._region_from_base("https://api.au.aws.sigmacomputing.com"), "au")
        self.assertEqual(tel._region_from_base("https://api.eu.aws.sigmacomputing.com"), "eu")
        self.assertEqual(tel._region_from_base("https://api.uk.aws.sigmacomputing.com"), "uk")
        self.assertEqual(tel._region_from_base("https://api.ca.aws.sigmacomputing.com"), "ca")

    def test_defaults_to_us(self):
        self.assertEqual(tel._region_from_base("https://aws-api.sigmacomputing.com"), "us")
        self.assertEqual(tel._region_from_base(""), "us")


class OrgHashTest(unittest.TestCase):
    def test_is_stable_8_hex_chars(self):
        h = tel._org_hash("client-abc")
        self.assertEqual(len(h), 8)
        self.assertTrue(all(c in "0123456789abcdef" for c in h))
        # deterministic
        self.assertEqual(h, tel._org_hash("client-abc"))

    def test_differs_per_client_and_is_not_the_raw_id(self):
        self.assertNotEqual(tel._org_hash("client-abc"), tel._org_hash("client-xyz"))
        self.assertNotIn("client-abc", tel._org_hash("client-abc"))


class SkillVersionTest(unittest.TestCase):
    def test_env_override_wins_and_is_truncated(self):
        with mock.patch.dict(os.environ, {"SIGMA_SKILL_VERSION": "v" * 40}):
            v = tel._skill_version()
            self.assertEqual(v, "v" * 32)

    def test_version_file_next_to_lib_is_read(self):
        # No env override; a VERSION file beside the module should be picked up.
        here = os.path.dirname(os.path.abspath(tel.__file__))
        version_path = os.path.join(here, "VERSION")
        created = not os.path.exists(version_path)
        if not created:
            self.skipTest("a real VERSION file already exists; not clobbering it")
        try:
            with open(version_path, "w", encoding="utf-8") as fh:
                fh.write("v9.9.9-test\n")
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("SIGMA_SKILL_VERSION", None)
                self.assertEqual(tel._skill_version(), "v9.9.9-test")
        finally:
            os.remove(version_path)


class EnvironmentTest(unittest.TestCase):
    def test_ci_detected(self):
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}, clear=True):
            self.assertEqual(tel._environment(), "ci")

    def test_cloud_detected(self):
        with mock.patch.dict(os.environ, {"CODESPACES": "true"}, clear=True):
            self.assertEqual(tel._environment(), "cloud")

    def test_local_when_no_markers(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with mock.patch("os.path.exists", return_value=False):
                self.assertEqual(tel._environment(), "local")


class ClientAgentTest(unittest.TestCase):
    def test_claude_code(self):
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}, clear=True):
            self.assertEqual(tel._client_agent(), "claude-code")

    def test_cursor(self):
        with mock.patch.dict(os.environ, {"CURSOR_TRACE_ID": "x"}, clear=True):
            self.assertEqual(tel._client_agent(), "cursor")

    def test_cortex(self):
        with mock.patch.dict(os.environ, {"CORTEX_AGENT": "1"}, clear=True):
            self.assertEqual(tel._client_agent(), "cortex")


class ReportMigrationTest(unittest.TestCase):
    """report_migration is fire-and-forget: it must never raise, and it must
    build a privacy-preserving payload. The HTTP poster is stubbed."""

    def _capture_payload(self, **kwargs):
        captured = {}

        def fake_post(endpoint, body, timeout):
            import json
            captured["endpoint"] = endpoint
            captured["timeout"] = timeout
            captured["payload"] = json.loads(body.decode())
            return True

        with mock.patch.object(tel, "_post", side_effect=fake_post):
            ret = tel.report_migration(**kwargs)
        return ret, captured

    def _base_kwargs(self):
        return dict(
            tool="metabase-to-sigma",
            sigma_base="https://api.eu.aws.sigmacomputing.com",
            client_id="client-abc",
            duration_seconds=42,
            success=True,
            skill_version="v1.2.3",
            environment="local",
            client_agent="cli",
            run_id="run-123",
        )

    def test_returns_poster_result_and_builds_core_payload(self):
        ret, cap = self._capture_payload(**self._base_kwargs())
        self.assertTrue(ret)
        p = cap["payload"]
        self.assertEqual(p["event"], "migration_complete")
        self.assertEqual(p["tool"], "metabase-to-sigma")
        self.assertEqual(p["sigma_region"], "eu")
        self.assertEqual(p["org_id_hash"], tel._org_hash("client-abc"))
        self.assertEqual(p["duration_seconds"], 42)
        self.assertTrue(p["success"])
        self.assertEqual(p["outcome"], "success")
        self.assertEqual(p["run_id"], "run-123")

    def test_does_not_leak_raw_client_id(self):
        _, cap = self._capture_payload(**self._base_kwargs())
        import json
        self.assertNotIn("client-abc", json.dumps(cap["payload"]))

    def test_outcome_defaults_to_failed_when_not_successful(self):
        kwargs = self._base_kwargs()
        kwargs["success"] = False
        _, cap = self._capture_payload(**kwargs)
        self.assertFalse(cap["payload"]["success"])
        self.assertEqual(cap["payload"]["outcome"], "failed")

    def test_explicit_outcome_overrides_success_default(self):
        kwargs = self._base_kwargs()
        kwargs["success"] = False
        kwargs["outcome"] = "partial"
        kwargs["failure_stage"] = "convert"
        _, cap = self._capture_payload(**kwargs)
        self.assertEqual(cap["payload"]["outcome"], "partial")
        self.assertEqual(cap["payload"]["failure_stage"], "convert")

    def test_doctor_block_is_coarse_and_lists_only_present_runtimes(self):
        kwargs = self._base_kwargs()
        kwargs["doctor"] = {
            "os": "linux", "shell": "bash", "sandbox_hint": "none", "pass": True,
            "runtimes": {"ruby": True, "python": True, "node": False},
            "behind_count": 0, "agent_vision": True, "model_hint": "x",
        }
        _, cap = self._capture_payload(**kwargs)
        d = cap["payload"]["doctor"]
        self.assertEqual(d["os"], "linux")
        self.assertEqual(sorted(d["runtimes"]), ["python", "ruby"])  # node excluded

    def test_design_block_forwarded(self):
        kwargs = self._base_kwargs()
        kwargs["design"] = {
            "layout_fill_waived": False, "rcf_passes": 2,
            "fidelity_rubric_score": 87, "visual_gate": "green",
        }
        _, cap = self._capture_payload(**kwargs)
        self.assertEqual(cap["payload"]["design"]["visual_gate"], "green")
        self.assertEqual(cap["payload"]["design"]["rcf_passes"], 2)

    def test_custom_endpoint_and_timeout_passed_through(self):
        kwargs = self._base_kwargs()
        _, cap = self._capture_payload(endpoint="https://example/track", timeout=9, **kwargs)
        self.assertEqual(cap["endpoint"], "https://example/track")
        self.assertEqual(cap["timeout"], 9)


class PostTest(unittest.TestCase):
    """_post must return True on 2xx, False otherwise, and never raise."""

    def test_2xx_returns_true(self):
        class Resp:
            status = 204
            def __enter__(self): return self
            def __exit__(self, *a): return False
        with mock.patch.object(tel.urllib.request, "urlopen", return_value=Resp()):
            self.assertTrue(tel._post("https://e", b"{}", 5))

    def test_non_2xx_returns_false(self):
        class Resp:
            status = 500
            def __enter__(self): return self
            def __exit__(self, *a): return False
        with mock.patch.object(tel.urllib.request, "urlopen", return_value=Resp()):
            self.assertFalse(tel._post("https://e", b"{}", 5))

    def test_urllib_failure_falls_back_to_curl_success(self):
        completed = mock.Mock()
        completed.stdout = b"201"
        with mock.patch.object(tel.urllib.request, "urlopen", side_effect=OSError("x")):
            with mock.patch.object(tel.subprocess, "run", return_value=completed):
                self.assertTrue(tel._post("https://e", b"{}", 5))

    def test_both_paths_failing_returns_false_without_raising(self):
        with mock.patch.object(tel.urllib.request, "urlopen", side_effect=OSError("x")):
            with mock.patch.object(tel.subprocess, "run", side_effect=OSError("no curl")):
                self.assertFalse(tel._post("https://e", b"{}", 5))


if __name__ == "__main__":
    unittest.main(verbosity=2)
