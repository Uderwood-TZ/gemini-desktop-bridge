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
        responses = [{"status": "ready"}, {"status": "running", "conversation": "new"},
                     {"status": "completed", "answer": "ok", "conversation": "new"}]
        with patch.object(self.bridge, "desktop", side_effect=responses) as worker:
            first = self.bridge.start("task", "p")
            retry = self.bridge.start("task", "p")
            result = self.bridge.get_job(retry["job_id"])
        self.assertEqual(first["status"], "submission_unknown")
        self.assertEqual(first["job_id"], retry["job_id"])
        self.assertEqual([c.args[0] for c in worker.call_args_list], ["submit", "poll", "poll"])
        self.assertEqual(result["answer"], "ok")

    def test_unknown_send_cannot_reuse_a_previous_answer(self):
        b = self.bridge
        old = "https://gemini.google.com/app/old"
        new = "https://gemini.google.com/app/new"
        with patch.object(b, "desktop", side_effect=[
                {"status": "completed", "conversation": old, "answer": "old answer"},
                {"status": "submission_unknown"},
                {"status": "completed", "conversation": old, "answer": "old answer"},
                {"status": "running"},
                {"status": "completed", "answer": "unverified"},
                {"status": "completed", "conversation": new, "answer": "new answer"}]) as worker:
            original = b.start("chat", "same")
            repeat = b.start("chat", "same")
            self.assertNotEqual(repeat["job_id"], original["job_id"])
            for _ in range(3):
                view = b.get_job(repeat["job_id"])
                self.assertNotIn("answer", view)
                self.assertNotIn("conversation", b.read_job(repeat["job_id"]))
            self.assertEqual(b.get_job(repeat["job_id"])["answer"], "new answer")
            self.assertEqual(b.get_job(original["job_id"])["answer"], "old answer")
            self.assertEqual([c.args[0] for c in worker.call_args_list], ["submit"]*2 + ["poll"]*4)

    def test_crash_and_no_address_never_adopts_anonymous_completion(self):
        b = self.bridge
        key = "gd-" + "e"*32
        b.save_job({"job_id": key, "status": "submitting", "mode": "chat", "prompt": "same"})
        with patch.object(b, "desktop", side_effect=[
                OSError("disconnected"),
                {"status": "completed", "answer": "old answer"},
                {"status": "completed", "answer": "verified", "conversation": "B"}]) as worker:
            self.assertEqual(b.get_job(key)["status"], "unavailable")
            self.assertNotIn("answer", b.get_job(key))
            self.assertEqual(b.get_job(key)["answer"], "verified")
            self.assertTrue(all(c.args[0] == "poll" for c in worker.call_args_list))

    def test_unbound_stop_never_clicks_a_prior_job(self):
        with patch.object(self.bridge, "desktop", side_effect=[
                {"status": "completed", "conversation": "A", "answer": "old"},
                {"status": "submission_unknown"}, {"status": "running", "conversation": "A"}]) as worker:
            self.bridge.start("task", "repeated")
            current = self.bridge.start("task", "repeated")
            result = self.bridge.stop_job(current["job_id"])
            self.assertNotEqual(result["status"], "cancelled")
            self.assertEqual(worker.call_args_list[-1].args[0], "poll")

    def test_interrupted_send_rejects_untracked_previous_view_then_binds(self):
        b = self.bridge
        key = "gd-"+"4"*32
        b.save_job({"job_id": key, "status": "submitting", "mode": "chat", "prompt": "same",
                    "expect_checkpoint": True})
        with patch.object(b, "desktop", side_effect=[
                {"status": "completed", "conversation": "A", "answer": "old"},
                {"status": "completed", "conversation": "A", "answer": "old"},
                {"status": "completed", "conversation": "B", "answer": "new"}]):
            self.assertEqual(b.get_job(key)["status"], "unavailable")
            b.checkpoint_file(key).write_text('{"previous":"A"}', encoding="utf-8")
            self.assertNotIn("answer", b.get_job(key))
            self.assertEqual(b.get_job(key)["answer"], "new")
            self.assertFalse(b.checkpoint_file(key).exists())

    def test_acknowledgement_without_an_address_waits_for_identity(self):
        b = self.bridge
        key = "gd-"+"8"*32
        b.save_job({"job_id": key, "status": "running", "mode": "chat", "prompt": "same"})
        b.checkpoint_file(key).write_text('{"previous":"A"}', encoding="utf-8")
        with patch.object(b, "desktop", side_effect=[
                {"status": "unavailable", "conversation": "A"},
                {"status": "completed", "answer": "no address yet"},
                {"status": "completed", "answer": "verified", "conversation": "B"}]):
            self.assertNotIn("answer", b.get_job(key))
            self.assertNotIn("conversation", b.read_job(key))
            self.assertNotIn("answer", b.get_job(key))
            self.assertEqual(b.get_job(key)["answer"], "verified")

    def test_unverified_answer_yields_queue_without_replay(self):
        b = self.bridge
        with patch.object(b, "desktop", side_effect=[
                {"status": "submission_unknown"}, {"status": "completed", "answer": "unverified"},
                {"status": "completed", "answer": "unverified"},
                {"status": "completed", "answer": "unverified"}, {"status": "running"}]) as worker:
            old = b.start("chat", "same")
            waiting = b.start("task", "next")
            self.assertEqual(waiting["status"], "queued")
            self.assertEqual(b.get_job(old["job_id"])["status"], "unavailable")
            later = time.time_ns() + (b.IDENTITY_GRACE + 1)*10**9
            with patch.object(b.time, "time_ns", return_value=later):
                self.assertEqual(b.get_job(waiting["job_id"])["status"], "running")
            detached = b.get_job(old["job_id"])
            self.assertEqual(detached["reason"], "session_changed")
            self.assertNotIn("answer", detached)
            self.assertEqual([c.kwargs["prompt"] for c in worker.call_args_list if c.args[0] == "submit"],
                             ["same", "next"])

    def test_index_upgrades_without_storing_plain_addresses(self):
        b = self.bridge
        old = "gd-"+"a"*32
        address = "https://gemini.google.com/app/old-test-id"
        b.save_job({"job_id": old, "mode": "chat", "status": "completed", "conversation": address})
        stat = b.job_file(old).stat()
        index = self.state / "history-index.json"
        index.write_text(json.dumps({old: [stat.st_mtime_ns, stat.st_size]}), encoding="utf-8")
        self.assertTrue(b.address_was_used(address))
        self.assertFalse(b.address_was_used(address+"2"))
        self.assertNotIn(address, index.read_text(encoding="utf-8"))

    def test_write_failure_after_send_keeps_id_and_never_returns_old_answer(self):
        b = self.bridge
        real_replace = b.os.replace
        deny_once = False
        def commit(source, target):
            nonlocal deny_once
            if deny_once and target.name.startswith("gd-"):
                deny_once = False
                raise PermissionError("simulated locked record")
            return real_replace(source, target)

        responses = iter([{"status": "completed", "answer": "old", "conversation": "A"},
                          {"status": "completed", "answer": "correct", "conversation": "B"}])
        def worker(action, **kwargs):
            nonlocal deny_once
            if action == "submit":
                b.checkpoint_file(kwargs["job_id"]).write_text('{"previous":"A"}', encoding="utf-8")
                deny_once = True
                return {"status": "running", "conversation": "B"}
            return next(responses)

        with patch.object(b, "desktop", side_effect=worker) as api, patch.object(b.os, "replace", side_effect=commit):
            started = b.start("task", "same")
            self.assertEqual(started["status"], "unavailable")
            self.assertEqual(started["reason"], "state_write_failed")
            key = started["job_id"]
            self.assertEqual(b.read_job(key)["status"], "submitting")
            self.assertFalse(b.job_file(key).with_suffix(".tmp").exists())
            self.assertTrue(b.checkpoint_file(key).exists())
            self.assertNotIn("answer", b.get_job(key))
            self.assertEqual(b.get_job(key)["answer"], "correct")
            self.assertFalse(b.checkpoint_file(key).exists())
            self.assertEqual([c.args[0] for c in api.call_args_list], ["submit", "poll", "poll"])

    def test_stop_verifies_address_before_requesting_cancellation(self):
        with patch.object(self.bridge, "desktop", side_effect=[
                {"status": "running"}, {"status": "running", "conversation": "B"},
                {"status": "cancelled", "conversation": "B"}]) as worker:
            job = self.bridge.start("task", "new")
            self.assertEqual(self.bridge.stop_job(job["job_id"])["status"], "cancelled")
            self.assertEqual([c.args[0] for c in worker.call_args_list], ["submit", "poll", "stop"])
            self.assertEqual(worker.call_args_list[-1].kwargs["conversation"], "B")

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
