import importlib
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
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
        version = plugin["version"]
        self.assertIn('VERSION = "' + version + '"', (PLUGIN / "server.py").read_text(encoding="utf-8"))
        self.assertIn(f"refs/tags/v{version}.zip", (ROOT / "README.md").read_text(encoding="utf-8"))
        notes = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        overview, *releases = notes.split("\n## ")
        self.assertTrue(releases[0].startswith(f"v{version} — "))
        for section in releases:
            tag = section.split(" ", 1)[0]
            with self.subTest(release=tag):
                self.assertIn(f"/releases/tag/{tag})", overview)
                self.assertTrue("**解决的问题**" in section or "**最初需求**" in section)
                for field in ("触发场景", "处理方式", "验证与复现", "适用范围"):
                    self.assertIn(f"**{field}**", section)
                self.assertIn(f"/tree/{tag}/tests)", section)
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

    def test_model_presets_and_model_specific_queue(self):
        self.assertEqual(self.bridge.choose_model("neon", "high"), "neon")
        self.assertEqual(self.bridge.choose_model(None, "complex"), "carbon")
        with self.assertRaises(self.bridge.DesktopError):
            self.bridge.choose_model("helium", "deep")
        with patch.object(self.bridge, "desktop", side_effect=[
                {"status": "running", "selected_model": "helium"},
                {"status": "running", "conversation": "old-view"},
        ]) as api:
            first = self.bridge.start("chat", "same question", model="helium")
            second = self.bridge.start("chat", "same question", model="neon")
            self.assertNotEqual(first["job_id"], second["job_id"])
            self.assertEqual(first["selected_model"], "helium")
            self.assertEqual(first["reasoning_preset"], "everyday")
            self.assertEqual(second["requested_model"], "neon")
            self.assertEqual(api.call_args_list[0].kwargs["model"], "helium")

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
            {"status": "completed", "answer": "ok", "conversation": "thread"},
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

    def test_active_job_or_confirmation_queues_without_sending(self):
        for observed in ("running", "needs_confirmation", "unavailable"):
            with self.subTest(status=observed):
                with patch.object(self.bridge, "desktop", side_effect=[{"status": "running"}, {"status": observed}]) as api:
                    old = self.bridge.start("task", "old task")
                    new = self.bridge.start("chat", "new question")
                    self.assertEqual(new["status"], "queued")
                    self.assertEqual(new["waiting_for"], observed)
                    self.assertNotEqual(new["job_id"], old["job_id"])
                    self.assertEqual(self.bridge.stop_job(new["job_id"])["status"], "cancelled")
                self.assertEqual([call.args[0] for call in api.call_args_list], ["submit", "poll"])
                job = self.bridge.read_job(old["job_id"])
                job["status"] = "detached"
                self.bridge.save_job(job)

    def test_windows_share_fifo_without_sharing_answers(self):
        calls = []

        def desktop(action, **args):
            calls.append((action, args["prompt"]))
            if action == "submit":
                return {"status": "running", "title": "private title"}
            return {"status": "completed", "answer": args["prompt"] + " reply"}

        with patch.object(self.bridge, "desktop", side_effect=desktop):
            with self.bridge.desktop_lock():
                first = self.bridge.start("chat", "first")
                second = self.bridge.start("task", "second")
                third = self.bridge.start("chat", "third")
                self.assertEqual([j["queue_position"] for j in [first, second, third]], [1, 2, 3])
                self.assertEqual(self.bridge.status()["queue_length"], 3)
                self.assertFalse(calls)
            for _ in range(2):
                queued = self.bridge.get_job(third["job_id"])
                self.assertEqual(queued["status"], "queued")
                self.assertNotIn("answer", queued)
                self.assertNotIn("title", queued)
            self.assertEqual(self.bridge.get_job(third["job_id"])["status"], "running")
            for job, expected in ((first, "first"), (second, "second"), (third, "third")):
                self.assertEqual(self.bridge.get_job(job["job_id"])["answer"], expected + " reply")
        self.assertEqual([p for a, p in calls if a == "submit"], ["first", "second", "third"])

    def test_slow_submission_does_not_block_another_window(self):
        entered = threading.Event()
        release = threading.Event()

        def slow_submit(*args, **kwargs):
            entered.set()
            self.assertTrue(release.wait(8))
            return {"status": "running"}

        with patch.object(self.bridge, "desktop", side_effect=slow_submit) as api, ThreadPoolExecutor(2) as pool:
            first = pool.submit(self.bridge.start, "chat", "alpha\r\nbeta")
            try:
                self.assertTrue(entered.wait(3))
                duplicate = pool.submit(self.bridge.start, "chat", "alpha\nbeta").result(timeout=2)
                self.assertEqual(duplicate["status"], "submitting")
                other = pool.submit(self.bridge.chat, "different", 180).result(timeout=2)
                self.assertEqual(other["status"], "queued")
                self.assertEqual(self.bridge.status()["status"], "busy")
                self.assertEqual(self.bridge.get_job(other["job_id"])["queue_position"], 1)
                self.assertEqual(self.bridge.detach_job(other["job_id"])["status"], "detached")
                self.assertNotIn("prompt", self.bridge.read_job(other["job_id"]))
            finally:
                release.set()
            self.assertEqual(first.result(timeout=3)["job_id"], duplicate["job_id"])
            self.bridge.detach_job(duplicate["job_id"])
            self.assertEqual(api.call_count, 1)

    def test_cross_process_lock_owner_exit_and_duplicate_queued_requests(self):
        # A separate Windows process dies while holding the real desktop.lock.
        code = ("import sys, pathlib, os; sys.path.insert(0, sys.argv[1]); import server; "
                "server.STATE=pathlib.Path(sys.argv[2]); lock=server.desktop_lock(); lock.__enter__(); "
                "print('ready',flush=True); input(); os._exit(0)")
        child = subprocess.Popen([sys.executable, "-c", code, str(PLUGIN), str(self.state)],
                                 stdout=subprocess.PIPE, stdin=subprocess.PIPE, text=True)
        with child, patch.object(self.bridge, "desktop", return_value={"status": "running"}) as api:
            try:
                self.assertEqual(child.stdout.readline().strip(), "ready")
                with ThreadPoolExecutor(6) as pool:
                    results = list(pool.map(lambda _: self.bridge.start("task", "one"), range(6)))
                self.assertEqual(len({j["job_id"] for j in results}), 1)
                self.assertTrue(all(j["status"] == "queued" for j in results))
                api.assert_not_called()
            finally:
                child.communicate("\n", timeout=5)
            self.assertEqual(self.bridge.get_job(results[0]["job_id"])["status"], "running")
            api.assert_called_once_with("submit", mode="task", prompt="one", job_id=results[0]["job_id"])

    def test_cached_answer_while_busy_and_expired_queue_never_sends(self):
        with patch.object(self.bridge, "desktop", return_value={"status": "completed", "answer": "ok"}) as api:
            old = self.bridge.start("chat", "first")
            with self.bridge.desktop_lock():
                new = self.bridge.start("task", "second")
                self.assertEqual(self.bridge.get_job(old["job_id"])["answer"], "ok")
            later = time.time_ns() + (self.bridge.QUEUE_TTL + 1) * 10**9
            with patch.object(self.bridge.time, "time_ns", return_value=later):
                expired = self.bridge.get_job(new["job_id"])
            self.assertEqual(expired["reason"], "queue_expired")
            self.assertNotIn("prompt", self.bridge.read_job(new["job_id"]))
            self.assertEqual(api.call_count, 1)

    def test_interrupted_promotion_never_resends(self):
        with self.bridge.desktop_lock():
            new = self.bridge.start("task", "once")
        key = new["job_id"]
        pending = self.bridge.pending_file(key)
        job = self.bridge.read_job(key)
        job["status"] = "submitting"
        self.bridge.job_file(key).write_text(json.dumps(job), encoding="utf-8")
        with patch.object(self.bridge, "desktop", return_value={
                "status": "completed", "answer": "ok", "conversation": "verified"}) as api:
            self.assertEqual(self.bridge.get_job(key)["status"], "completed")
            self.assertFalse(pending.exists())
            self.assertEqual([c.args[0] for c in api.call_args_list], ["poll"])

    def test_invalid_history_cannot_block_or_redirect_new_jobs(self):
        self.state.mkdir()
        for i, data in enumerate(("", "[]", '{"status":"running"}',
                                  json.dumps({"job_id": "gd-" + "f"*32, "mode": "task",
                                              "status": "running", "prompt": "wrong"}))):
            key = "gd-" + str(i)*32
            self.bridge.job_file(key).write_text(data, encoding="utf-8")
            with self.assertRaises(self.bridge.InvalidRecord):
                self.bridge.get_job(key)
            self.assertEqual(self.bridge.job_file(key).read_text(encoding="utf-8"), data)
        with patch.object(self.bridge, "desktop", return_value={"status": "running"}) as api:
            result = self.bridge.start("chat", "real")
            self.assertEqual(result["status"], "running")
            api.assert_called_once_with("submit", mode="chat", prompt="real", job_id=result["job_id"])

    def test_unchanged_history_is_not_reparsed_and_index_is_disposable(self):
        self.state.mkdir()
        for i in range(160):
            self.bridge.save_job({"job_id": "gd-" + format(i, "032x"), "status": "completed",
                                  "mode": "chat", "answer": "private answer"})
        self.assertIsNone(self.bridge.active_job())
        with patch.object(self.bridge, "load_record", wraps=self.bridge.load_record) as load:
            self.assertIsNone(self.bridge.active_job())
            self.assertEqual(load.call_count, 0)
        index = self.state / "history-index.json"
        self.assertNotIn("private answer", index.read_text(encoding="utf-8"))
        key = "gd-" + "0"*32
        self.bridge.save_job({"job_id": key, "status": "running", "mode": "chat", "prompt": "new"})
        self.assertEqual(self.bridge.active_job()["job_id"], key)
        index.write_text("broken", encoding="utf-8")
        self.assertEqual(self.bridge.active_job()["job_id"], key)

    def test_expired_queue_read_and_cancel_do_not_touch_active_window(self):
        with patch.object(self.bridge, "desktop", return_value={"status": "running"}) as api:
            active = self.bridge.start("chat", "other window")
            with self.bridge.desktop_lock():
                first = self.bridge.start("task", "expired")
                second = self.bridge.start("chat", "also expired")
            later = time.time_ns() + (self.bridge.QUEUE_TTL + 1) * 10**9
            with patch.object(self.bridge.time, "time_ns", return_value=later):
                self.assertEqual(self.bridge.stop_job(second["job_id"]).get("reason"), "queue_expired")
                self.assertEqual(self.bridge.get_job(first["job_id"])["reason"], "queue_expired")
            self.assertEqual(api.call_count, 1)
            self.assertEqual(self.bridge.active_job()["job_id"], active["job_id"])

    def test_multiple_processes_after_incomplete_index_write(self):
        self.state.mkdir()
        changed = "gd-" + "a"*32
        unchanged = "gd-" + "b"*32
        for key in (changed, unchanged):
            self.bridge.save_job({"job_id": key, "status": "completed", "mode": "chat", "answer": "ok"})
        self.assertIsNone(self.bridge.active_job())
        setup = """
import sys, pathlib, os
sys.path.insert(0, sys.argv[1])
import server as s
s.STATE = pathlib.Path(sys.argv[2])
def refuse(*args, **kwargs):
    raise AssertionError('unexpected desktop operation')
s.desktop = refuse
"""
        crash = setup + """
with s.queue_lock():
    s.save_job(dict(job_id=sys.argv[3], status='running', mode='task', prompt='active after crash'))
    (s.STATE / 'history-index.tmp').write_text('{', encoding='utf-8')
    print('locked', flush=True)
    input()
    os._exit(1)
"""
        client = setup + """
print('ready', flush=True)
print(s.start('chat','shared')['job_id'], flush=True)
print(s.start('chat',sys.argv[3])['job_id'], flush=True)
"""
        def launch(code, name):
            p = subprocess.Popen([sys.executable, "-c", code, str(PLUGIN), str(self.state), name],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            self.addCleanup(p.__exit__, None, None, None)
            self.addCleanup(lambda: p.kill() if p.poll() is None else None)
            return p
        with self.bridge.desktop_lock():
            holder = launch(crash, changed)
            self.assertEqual(holder.stdout.readline().strip(), "locked")
            clients = [launch(client, f"prompt {i}") for i in range(4)]
            for child in clients:
                self.assertEqual(child.stdout.readline().strip(), "ready")
            holder.communicate("\n", timeout=5)
            self.assertEqual(holder.returncode, 1)
            ids = [p.communicate(timeout=10)[0].splitlines() for p in clients]
            self.assertTrue(all(p.returncode == 0 for p in clients))
            self.assertEqual(len(set(pair[0] for pair in ids)), 1)
            self.assertEqual(len(set(pair[1] for pair in ids)), 4)
            with self.bridge.queue_lock():
                self.assertEqual(len(self.bridge.waiting_jobs()), 5)
                self.assertEqual(self.bridge.active_job()["job_id"], changed)
            index = json.loads((self.state / "history-index.json").read_text(encoding="utf-8"))
            self.assertEqual(set(index), {unchanged})

    def test_damaged_counter_and_unrecognized_status_do_not_block_next_request(self):
        self.state.mkdir()
        for i, extra in enumerate([{"empty_checks": "three"}, {"empty_since_ns": []},
                                   {"status": "unknown"}, {"conversation": ["not a URL"]}]):
            item = {"job_id": "gd-" + str(i)*32, "status": "running", "mode": "chat",
                    "prompt": "malformed", **extra}
            self.bridge.save_job(item)
            with self.assertRaises(self.bridge.InvalidRecord):
                self.bridge.read_job(item["job_id"])
        self.assertIsNone(self.bridge.active_job())

    def test_duplicate_waiters_cannot_exhaust_the_mcp_pool(self):
        # Six simultaneous callers should share one wait for the same in-flight chat.
        gate, entered = threading.Event(), threading.Event()
        def sleep(_):
            entered.set()
            gate.wait(5)
        start = {"status": "running", "job_id": "gd-" + "1"*32}
        done = {**start, "status": "completed", "answer": "done"}
        with patch.object(self.bridge, "start", return_value=start), \
                patch.object(self.bridge, "get_job", return_value=done), \
                patch.object(self.bridge.time, "sleep", side_effect=sleep), ThreadPoolExecutor(6) as pool:
            first = pool.submit(self.bridge.chat, "same", 10)
            try:
                self.assertTrue(entered.wait(2))
                more = [pool.submit(self.bridge.chat, "same", 10) for _ in range(5)]
                for future in more:
                    self.assertEqual(future.result(timeout=1), start)
            finally:
                gate.set()
            self.assertEqual(first.result(timeout=2), done)

    def test_transient_failure_retries_poll_only(self):
        with patch.object(self.bridge, "desktop", side_effect=[
                {"status": "running"}, OSError("temporary"), {"status": "completed", "answer": "ok"}
        ]) as api, patch.object(self.bridge.time, "sleep"):
            self.assertEqual(self.bridge.chat("once", 5)["answer"], "ok")
            self.assertEqual([c.args[0] for c in api.call_args_list], ["submit", "poll", "poll"])

    def test_stalled_chat_releases_queue_without_replay(self):
        def stuck(action, **arguments):
            if action == "submit":
                return {"status": "running"}
            return {"status": "running", "awaiting_conversation": True}

        with patch.object(self.bridge, "desktop", side_effect=stuck) as api:
            old = self.bridge.start("chat", "stalled")
            self.bridge.get_job(old["job_id"])
            queued = self.bridge.start("task", "next")
            self.assertEqual(queued["status"], "queued")
            later = time.time_ns() + 121 * 10**9
            with patch.object(self.bridge.time, "time_ns", return_value=later):
                self.assertEqual(self.bridge.get_job(queued["job_id"])["status"], "running")
            result = self.bridge.get_job(old["job_id"])
            self.assertEqual((result["status"], result["reason"]), ("detached", "no_conversation"))
            self.assertEqual([c.kwargs["prompt"] for c in api.call_args_list if c.args[0] == "submit"],
                             ["stalled", "next"])

    def test_empty_chat_watchdog_protects_progress_tasks_and_confirmation(self):
        for fields in ({"mode": "task"}, {"conversation": "saved"}, {"saw_progress": True}, {}):
            job = {"mode": "chat", "empty_since_ns": 1, "empty_checks": 10, **fields}
            state = "running" if fields else "needs_confirmation"
            observed = {"status": state, "awaiting_conversation": True}
            self.assertEqual(self.bridge.check_chat_progress(job, observed)["status"], state)
        job = {"mode": "chat", "empty_since_ns": 1, "empty_checks": 1}
        self.assertEqual(self.bridge.check_chat_progress(job, {
            "status": "running", "awaiting_conversation": True})["status"], "running")
        self.bridge.check_chat_progress(job, {"status": "unavailable"})
        self.assertNotIn("empty_since_ns", job)

    def test_stdio_ping_and_status_are_available_during_chat(self):
        # Run the actual JSON-RPC loop with a slow worker, without launching Gemini.
        code = """
import sys, pathlib, time
sys.path.insert(0, sys.argv[1])
import server
server.STATE = pathlib.Path(sys.argv[2])
def slow(action, **kwargs):
    (server.STATE / 'entered').touch()
    time.sleep(1.5)
    return {'status':'running'}
server.desktop = slow
server.serve()
"""
        child = subprocess.Popen([sys.executable, "-c", code, str(PLUGIN), str(self.state)],
                                 stdout=subprocess.PIPE, stdin=subprocess.PIPE, text=True)
        with child:
            child.stdin.write(json.dumps({"id": 1, "method": "tools/call", "params": {
                "name": "chat", "arguments": {"prompt": "sample", "timeout_seconds": 0}}}) + "\n")
            child.stdin.flush()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and not (self.state / "entered").exists():
                time.sleep(0.02)
            messages = [{"id": 2, "method": "ping"},
                        {"id": 3, "method": "tools/call", "params": {"name": "status"}}]
            output, _ = child.communicate("".join(json.dumps(m) + "\n" for m in messages), timeout=8)
        replies = [json.loads(line) for line in output.splitlines()]
        self.assertEqual([r["id"] for r in replies], [2, 3, 1])
        self.assertEqual(json.loads(replies[1]["result"]["content"][0]["text"])["status"], "busy")

    def test_login_is_not_triggered_by_prompt(self):
        with patch.object(self.bridge, "desktop", return_value={"status": "error", "message": "Google sign-in required"}) as api:
            result = self.bridge.start("chat", "sample prompt")
        self.assertEqual(result["status"], "failed")
        api.assert_called_once_with("submit", mode="chat", prompt="sample prompt", job_id=result["job_id"])

    def test_shutdown_does_not_close_main_desktop(self):
        with patch.object(self.bridge, "gemini_windows", return_value=[{"pid": 1234, "window": 5}]), \
             patch.object(self.bridge, "desktop") as api:
            with self.assertRaises(self.bridge.DesktopError):
                self.bridge.shutdown(force=True)
        api.assert_not_called()


if __name__ == "__main__":
    unittest.main()
