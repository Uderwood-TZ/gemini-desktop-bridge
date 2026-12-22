import importlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins" / "gemini-desktop-bridge"


class PackagingTests(unittest.TestCase):
    def test_marketplace_and_manifests(self):
        marketplace = json.loads((ROOT / ".agents" / "plugins" / "marketplace.json").read_text(encoding="utf-8"))
        plugin = json.loads((PLUGIN / "plugin.json").read_text(encoding="utf-8"))
        legacy = json.loads((PLUGIN / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(marketplace["plugins"][0]["source"]["path"], "./plugins/gemini-desktop-bridge")
        self.assertEqual(plugin["name"], legacy["name"])
        self.assertEqual(plugin["version"], legacy["version"])
        for name in ("mcp.json", ".mcp.json"):
            config = json.loads((PLUGIN / name).read_text(encoding="utf-8"))
            entry = config["mcpServers"]["gemini-desktop-bridge"]
            self.assertEqual(entry["cwd"], "${PLUGIN_ROOT}")
            self.assertEqual(entry["command"], "cmd.exe")


@unittest.skipUnless(sys.platform == "win32", "The bridge requires Windows.")
class BridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(PLUGIN))
        cls.bridge = importlib.import_module("server")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / "state"
        self.patch_state = patch.object(self.bridge, "STATE", self.state)
        self.patch_state.start()
        self.addCleanup(self.patch_state.stop)

    def test_main_desktop_is_refused_before_launch(self):
        with patch.object(self.bridge, "gemini_windows", return_value=[{"pid": 1234, "window": 5}]), \
             patch.object(self.bridge, "IsolatedDesktop") as launch:
            result = self.bridge.desktop("submit", prompt="sample", mode="chat")
        self.assertEqual(result["status"], "error")
        launch.assert_not_called()

    def test_job_lifecycle_and_private_prompt(self):
        with patch.object(self.bridge, "desktop", side_effect=[{"status": "running"}, {"status": "completed", "answer": "12"}]) as api:
            submitted = self.bridge.start("chat", "sample prompt")
            self.assertNotIn("prompt", submitted)
            result = self.bridge.get_job(submitted["job_id"])
        self.assertEqual(result["answer"], "12")
        self.assertEqual(result["status"], "completed")
        self.assertEqual(api.call_args_list[0].args[0], "submit")
        self.assertEqual(api.call_args_list[1].args[0], "poll")
        self.assertNotIn("prompt", self.bridge.read_job(submitted["job_id"]))

    def test_task_onboarding_is_explicit(self):
        with patch.object(self.bridge, "desktop", side_effect=[{"status": "needs_confirmation"}, {"status": "running"}]) as api:
            submitted = self.bridge.start("task", "sample task")
            self.assertEqual(submitted["status"], "needs_confirmation")
            self.assertEqual(api.call_count, 1)
            result = self.bridge.confirm_task_onboarding(submitted["job_id"])
        self.assertEqual(result["status"], "running")
        self.assertEqual(api.call_args_list[1].args[0], "confirm_task_onboarding")

    def test_session_changed_poll_automatically_releases_tracking(self):
        with patch.object(self.bridge, "desktop", side_effect=[{"status": "running"}, {"status": "session_changed"}]) as api:
            old = self.bridge.start("task", "old task")
            result = self.bridge.get_job(old["job_id"])
        self.assertEqual(result["status"], "detached")
        self.assertEqual(result["reason"], "session_changed")
        self.assertIsNone(self.bridge.active_job())
        self.assertNotIn("prompt", self.bridge.read_job(old["job_id"]))
        self.assertEqual([call.args[0] for call in api.call_args_list], ["submit", "poll"])

    def test_identical_retry_returns_pending_or_just_completed_job(self):
        with patch.object(self.bridge, "desktop", side_effect=[
            {"status": "submission_unknown"}, {"status": "running", "conversation": "thread"},
            {"status": "completed", "answer": "ok"},
        ]) as api:
            original = self.bridge.start("task", "same text")
            pending = self.bridge.start("task", "same text")
            finished = self.bridge.start("task", "same text")
        self.assertEqual(pending["job_id"], original["job_id"])
        self.assertEqual(finished["job_id"], original["job_id"])
        self.assertEqual(finished["answer"], "ok")
        self.assertNotIn("conversation", pending)
        self.assertEqual(api.call_args_list[-1].kwargs["conversation"], "thread")
        self.assertEqual([call.args[0] for call in api.call_args_list], ["submit", "poll", "poll"])

    def test_worker_matches_complete_query_and_retries_loading_view(self):
        subprocess.run(["pwsh.exe", "-NoProfile", "-NonInteractive", "-File",
                        str(ROOT / "tests" / "test_queries.ps1")], check=True, timeout=20)

    def test_new_prompt_recovers_a_legacy_session_changed_job(self):
        old_id = "gd-" + "a" * 32
        self.state.mkdir()
        self.bridge.save_job({"job_id": old_id, "mode": "task", "status": "session_changed", "prompt": "old task"})
        with patch.object(self.bridge, "desktop", side_effect=[{"status": "session_changed"}, {"status": "running"}]) as api:
            new = self.bridge.start("chat", "new question")
        self.assertNotEqual(new["job_id"], old_id)
        self.assertEqual(new["status"], "running")
        self.assertEqual(self.bridge.read_job(old_id)["status"], "detached")
        self.assertEqual([call.args[0] for call in api.call_args_list], ["poll", "submit"])

    def test_matching_prompt_is_not_resubmitted_during_recovery(self):
        with patch.object(self.bridge, "desktop", side_effect=[{"status": "submission_unknown"}, {"status": "session_changed"}]) as api:
            old = self.bridge.start("chat", "same prompt")
            result = self.bridge.start("chat", "same prompt")
        self.assertEqual(result["job_id"], old["job_id"])
        self.assertEqual(result["status"], "detached")
        self.assertEqual([call.args[0] for call in api.call_args_list], ["submit", "poll"])

    def test_worker_terminal_recovery_is_preserved(self):
        with patch.object(self.bridge, "desktop", side_effect=[{"status": "running"},
                {"status": "detached", "reason": "session_changed"}, {"status": "running"}]) as api:
            old = self.bridge.start("task", "old task")
            new = self.bridge.start("chat", "new question")
        self.assertEqual(self.bridge.read_job(old["job_id"])["reason"], "session_changed")
        self.assertEqual(new["status"], "running")
        self.assertEqual([call.args[0] for call in api.call_args_list], ["submit", "poll", "submit"])

    def test_active_job_or_confirmation_still_blocks_new_prompt(self):
        for observed in ("running", "needs_confirmation", "unavailable"):
            with self.subTest(status=observed):
                with patch.object(self.bridge, "desktop", side_effect=[{"status": "running"}, {"status": observed}]) as api:
                    old = self.bridge.start("task", "old task")
                    with self.assertRaises(self.bridge.DesktopError):
                        self.bridge.start("chat", "new question")
                self.assertEqual([call.args[0] for call in api.call_args_list], ["submit", "poll"])
                job = self.bridge.read_job(old["job_id"])
                job["status"] = "detached"
                self.bridge.save_job(job)

    def test_login_is_not_triggered_by_prompt(self):
        with patch.object(self.bridge, "desktop", return_value={"status": "error", "message": "Google sign-in required"}) as api:
            result = self.bridge.start("chat", "sample prompt")
        self.assertEqual(result["status"], "failed")
        api.assert_called_once_with("submit", mode="chat", prompt="sample prompt")

    def test_shutdown_does_not_close_main_desktop(self):
        with patch.object(self.bridge, "gemini_windows", return_value=[{"pid": 1234, "window": 5}]), \
             patch.object(self.bridge, "desktop") as api:
            with self.assertRaises(self.bridge.DesktopError):
                self.bridge.shutdown(force=True)
        api.assert_not_called()


if __name__ == "__main__":
    unittest.main()
