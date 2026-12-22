"""Offline fault injection for IPC replies, startup races and MCP disconnects."""

import importlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch


PLUGIN = Path(__file__).resolve().parents[1] / "plugins" / "gemini-desktop-bridge"


@unittest.skipUnless(sys.platform == "win32", "The bridge requires Windows.")
class RecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(PLUGIN))
        cls.bridge = importlib.import_module("server")

    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.state = Path(root.name)
        state = patch.object(self.bridge, "STATE", self.state)
        state.start()
        self.addCleanup(state.stop)

    def test_wrong_action_reply_is_not_a_second_submission(self):
        responses = [{"status": "ready"}, {"status": "running"}, {"status": "completed", "answer": "ok"}]
        with patch.object(self.bridge, "desktop", side_effect=responses) as worker:
            first = self.bridge.start("task", "p")
            retry = self.bridge.start("task", "p")
            result = self.bridge.get_job(retry["job_id"])
        self.assertEqual(first["status"], "submission_unknown")
        self.assertEqual(first["job_id"], retry["job_id"])
        self.assertEqual([c.args[0] for c in worker.call_args_list], ["submit", "poll", "poll"])
        self.assertEqual(result["answer"], "ok")

    def test_completed_without_answer_does_not_erase_pending_task(self):
        with patch.object(self.bridge, "desktop", side_effect=[
                {"status": "completed", "pid": 4242}, {"status": "running"}]) as worker:
            first = self.bridge.start("task", "same task")
            retry = self.bridge.start("task", "same task")
            self.assertEqual(first["status"], "submission_unknown")
            self.assertEqual(first["job_id"], retry["job_id"])
            self.assertEqual(self.bridge.read_job(first["job_id"])["prompt"], "same task")
            self.assertEqual([c.args[0] for c in worker.call_args_list], ["submit", "poll"])

    def test_bad_poll_does_not_lose_identity_or_expose_partial_output(self):
        replies = [
            {"status": "completed", "answer": "   ", "conversation": "expected"},
            {"status": "completed", "answer": ["wrong type"], "conversation": "expected"},
            {"status": "completed", "answer": "missing identity"},
            {"status": "completed", "answer": "another job", "conversation": "wrong"},
            {"status": "running", "conversation": ["broken"]},
            {"status": "ready"},
            {"status": "cancelled"},
            {"status": "queued"},
            {"status": None},
            {},
        ]
        with patch.object(self.bridge, "desktop", side_effect=[
                {"status": "running", "conversation": "expected"}, *replies,
                {"status": "completed", "answer": "verified", "conversation": "expected"}]) as worker:
            job = self.bridge.start("chat", "original")
            for reply in replies:
                with self.subTest(reply=reply):
                    result = self.bridge.get_job(job["job_id"])
                    self.assertEqual(result["status"], "unavailable")
                    self.assertNotIn("answer", result)
                    self.assertEqual(self.bridge.read_job(job["job_id"])["conversation"], "expected")
            verified = self.bridge.get_job(job["job_id"])
            self.assertEqual(verified["answer"], "verified")
            self.assertEqual(sum(c.args[0] == "submit" for c in worker.call_args_list), 1)

    def test_unrecognized_result_fields_cannot_change_job_or_prompt(self):
        with patch.object(self.bridge, "desktop", side_effect=[
                {"status": "running", "job_id": "gd-"+"1"*32, "prompt": "other",
                 "mode": "task", "answer": "premature", "empty_checks": "bad"},
                {"status": "completed", "answer": "verified"}]) as worker:
            job = self.bridge.start("chat", "original")
            self.assertNotEqual(job["job_id"], "gd-"+"1"*32)
            self.assertEqual(job["mode"], "chat")
            self.assertNotIn("answer", job)
            self.assertEqual(self.bridge.get_job(job["job_id"])["answer"], "verified")
            self.assertEqual(worker.call_args_list[-1].kwargs["prompt"], "original")

    def test_stop_does_not_adopt_another_conversations_result(self):
        with patch.object(self.bridge, "desktop", side_effect=[
                {"status": "running", "conversation": "one"},
                {"status": "cancelled", "conversation": "two"}]):
            job = self.bridge.start("task", "same words")
            with self.assertRaises(self.bridge.DesktopError):
                self.bridge.stop_job(job["job_id"])
            current = self.bridge.read_job(job["job_id"])
            self.assertEqual((current["status"], current["conversation"]), ("running", "one"))

    def test_second_startup_miss_is_a_clear_unsent_failure(self):
        with patch.object(self.bridge, "gemini_windows", return_value=[]), \
                patch.object(self.bridge, "input_desktop_name", return_value="Default"), \
                patch.object(self.bridge, "IsolatedDesktop") as isolated, \
                patch.object(self.bridge, "gemini_executable", return_value=Path("test.exe")), \
                patch.object(self.bridge.time, "sleep"), \
                patch.object(self.bridge, "worker", return_value={"status": "needs_start"}) as worker:
            result = self.bridge.start("chat", "test")
            self.assertEqual(result["status"], "failed")
            self.assertIsNone(self.bridge.active_job())
            self.assertEqual(isolated.return_value.__enter__.return_value.launch.call_count, 1)
            self.assertEqual(worker.call_count, 2)

    def test_main_window_appearing_after_probe_blocks_launch(self):
        with patch.object(self.bridge, "gemini_windows", side_effect=[[], [{"pid": 123}]]), \
                patch.object(self.bridge, "input_desktop_name", return_value="Default"), \
                patch.object(self.bridge, "IsolatedDesktop") as isolated, \
                patch.object(self.bridge, "gemini_executable", return_value=Path("test.exe")), \
                patch.object(self.bridge.time, "sleep"), \
                patch.object(self.bridge, "worker", return_value={"status": "needs_start"}):
            result = self.bridge.start("chat", "test")
            isolated.return_value.__enter__.return_value.launch.assert_not_called()
            self.assertEqual(result["status"], "failed")

    def simulate_disconnect(self, cancel):
        code = """
import sys, pathlib, time
sys.path.insert(0, sys.argv[1])
import server
server.STATE = pathlib.Path(sys.argv[2])
def desktop(action, **kwargs):
    with (server.STATE / 'calls').open('a', encoding='utf-8') as f:
        f.write(action + '\\n')
    return {'status': 'running'}
server.desktop = desktop
server.serve()
"""
        p = subprocess.Popen([sys.executable, "-c", code, str(PLUGIN), str(self.state)],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        with p:
            try:
                request = {"id": 7, "method": "tools/call", "params": {
                    "name": "chat", "arguments": {"prompt": "offline", "timeout_seconds": 45}}}
                p.stdin.write(json.dumps(request) + "\n")
                p.stdin.flush()
                deadline = time.monotonic() + 4
                while not (self.state / "calls").exists() and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue((self.state / "calls").exists())
                if cancel:
                    p.stdin.write(json.dumps({"method": "notifications/cancelled",
                                              "params": {"requestId": 7}}) + "\n")
                    p.stdin.write(json.dumps({"method": "ping", "id": 8}) + "\n")
                    p.stdin.flush()
                    self.assertEqual(json.loads(p.stdout.readline())["id"], 8)
                output, _ = p.communicate(timeout=2)
            except BaseException:
                p.kill()
                p.communicate()
                raise
        self.assertEqual(p.returncode, 0)
        self.assertEqual((self.state / "calls").read_text().splitlines(), ["submit"])
        self.assertEqual(self.bridge.active_job()["status"], "running")
        if cancel:
            self.assertEqual(output, "")

    def test_cancelled_wait_keeps_remote_job(self):
        self.simulate_disconnect(True)

    def test_closed_connection_does_not_sleep_through_chat_timeout(self):
        self.simulate_disconnect(False)
