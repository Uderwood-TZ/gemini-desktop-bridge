"""CLI and MCP tools for the signed-in Windows Gemini desktop application."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import json
import msvcrt
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid

from isolation import DESKTOP_NAME, IsolatedDesktop, gemini_windows, input_desktop_name, terminate_isolated_gemini


PLUGIN = Path(__file__).resolve().parent
STATE = Path(os.environ.get("GEMINI_DESKTOP_BRIDGE_STATE_DIR",
                            str(Path(os.environ["LOCALAPPDATA"]) / "GeminiDesktopBridge" / "state")))
VERSION = "1.4.4"
MODEL_PRESETS = {"auto": "auto", "helium": "everyday", "neon": "deep", "carbon": "complex"}
MODEL_ALIASES = {"自动": "auto", "氦": "helium", "氖": "neon", "碳": "carbon"}
EFFORT_PRESETS = {"auto": "auto", "everyday": "helium", "deep": "neon", "complex": "carbon",
                  "low": "helium", "high": "neon", "max": "carbon"}
TERMINAL = {"completed", "failed", "cancelled", "detached"}
JOB_STATES = TERMINAL | {"queued", "submitting", "running", "submission_unknown", "needs_confirmation",
                         "unavailable", "session_changed", "cancellation_pending", "needs_start"}
CHAT_WAITER = threading.Lock()
QUEUE_TTL = 600
EMPTY_CHAT_TIMEOUT = 120
IDENTITY_GRACE = 15


class DesktopError(RuntimeError):
    pass


class DesktopBusy(DesktopError):
    pass


class InvalidRecord(DesktopError):
    pass


class StateWriteError(DesktopError):
    pass


def gemini_executable():
    root = Path(os.environ["LOCALAPPDATA"]) / "Google" / "Gemini"
    installations = []
    for folder in root.glob("app-*"):
        if re.fullmatch(r"app-\d+(?:\.\d+)+", folder.name) and (folder / "Gemini.exe").is_file():
            version = tuple(int(part) for part in folder.name[4:].split("."))
            installations.append((version, folder / "Gemini.exe"))
    if not installations:
        raise DesktopError("The installed Gemini desktop executable was not found.")
    return max(installations)[1]


def worker(desk, action, arguments):
    shell = shutil.which("pwsh.exe")
    if not shell:
        raise DesktopError("The installed PowerShell 7 runtime is unavailable.")
    token = uuid.uuid4().hex
    request_file = STATE / f"ipc-{token}.request.json"
    result_file = STATE / f"ipc-{token}.result.json"
    request_file.write_text(json.dumps({"action": action, **arguments}, ensure_ascii=True), encoding="utf-8")
    process = None
    try:
        process = desk.launch([shell, "-NoProfile", "-NonInteractive", "-File", PLUGIN / "desktop.ps1", request_file, result_file], PLUGIN)
        try:
            exit_code = process.wait(50)
        except TimeoutError:
            process.terminate()
            process.wait(5)
            raise DesktopError("The isolated Gemini worker timed out; the main desktop was never accessed.") from None
        if not result_file.exists():
            raise DesktopError(f"The isolated Gemini worker did not return a result (exit {exit_code}).")
        try:
            reply = json.loads(result_file.read_text(encoding="utf-8"))
        except ValueError:
            raise DesktopError("The isolated Gemini worker returned incomplete data.") from None
        if not isinstance(reply, dict) or not isinstance(reply.get("status"), str):
            raise DesktopError("The isolated Gemini worker returned an invalid result.")
        return reply
    finally:
        if process:
            process.close()
        request_file.unlink(missing_ok=True)
        result_file.unlink(missing_ok=True)


def desktop(action, **arguments):
    # Never start a second singleton instance while Gemini is on the user's desktop.
    if gemini_windows("Default"):
        return {"status": "error", "message": "Gemini is open on the main desktop. Close that instance before starting the isolated one. The main desktop will not be accessed."}
    if input_desktop_name() == DESKTOP_NAME:
        return {"status": "error", "message": "The isolation desktop is currently visible; refusing a call."}
    STATE.mkdir(parents=True, exist_ok=True)
    with IsolatedDesktop() as desk:
        reply = worker(desk, action, arguments)
        if reply["status"] == "needs_start":
            if action == "shutdown":
                return {"status": "stopped"}
            app = gemini_executable()
            # The user's Gemini may have started while the probe was running.
            if gemini_windows("Default") or input_desktop_name() == DESKTOP_NAME:
                return {"status": "error", "message": "Desktop isolation changed during startup. No isolated launch attempted."}
            process = desk.launch([app, "--force-renderer-accessibility"], app.parent)
            process.close()
            time.sleep(1)
            reply = worker(desk, action, arguments)
            if reply["status"] == "needs_start":
                reply = {"status": "not_ready" if action == "status" else "error",
                         "message": "Gemini did not start on the isolated desktop. No action was sent."}
        if gemini_windows("Default") or input_desktop_name() == DESKTOP_NAME:
            raise DesktopError("Gemini exited the isolation guarantee. No main-desktop control was attempted.")
        return reply


@contextmanager
def file_lock(name, timeout):
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / name).open("a+b") as lock:
        # Windows byte-range locks can extend beyond EOF. Never race initializing it.
        deadline = time.monotonic() + timeout
        while True:
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise DesktopBusy("Another Gemini desktop operation is still in progress.") from None
                time.sleep(0.05)
        try:
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def desktop_lock(timeout=30):
    return file_lock("desktop.lock", timeout)


def queue_lock():
    # Never acquire the desktop lock while holding this short-lived metadata lock.
    return file_lock("queue.lock", 5)


def job_file(job_id):
    if not isinstance(job_id, str) or not re.fullmatch(r"gd-[0-9a-f]{32}", job_id):
        raise DesktopError("Invalid Gemini Desktop job ID.")
    return STATE / (job_id + ".json")


def pending_file(job_id):
    # Older bridge processes only look for gd-*.json. They must not poll unsent jobs.
    return job_file(job_id).with_name("pending-" + job_id + ".json")


def checkpoint_file(job_id):
    return job_file(job_id).with_name("send-" + job_id + ".json")


def load_record(path, job_id, pending=False):
    try:
        job = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, RecursionError):
        job = None
    if (not isinstance(job, dict) or job.get("job_id") != job_id
            or job.get("mode") not in ("chat", "task")
            or not isinstance(job.get("status"), str)
            or job["status"] not in JOB_STATES
            or job.get("requested_model") not in (None, *MODEL_PRESETS)
            or job.get("selected_model") not in (None, *MODEL_PRESETS)
            or not isinstance(job.get("conversation", ""), str)
            or any(type(job.get(key, 0)) is not int for key in
                   ("empty_since_ns", "empty_checks", "identity_since_ns", "identity_checks"))
            or (job["status"] == "queued") != pending
            or (pending and type(job.get("queued_ns")) is not int)
            or (job["status"] not in TERMINAL and
                (not isinstance(job.get("prompt"), str) or not job["prompt"].strip()))):
        raise InvalidRecord("Invalid local Gemini job record. The original file was preserved.")
    return job


def read_job(job_id):
    path = job_file(job_id)
    if path.exists():
        return load_record(path, job_id)
    pending = pending_file(job_id)
    if pending.exists():
        return load_record(pending, job_id, pending=True)
    raise DesktopError("Gemini Desktop job ID not found.")


def save_job(job):
    waiting = pending_file(job["job_id"])
    path = waiting if job["status"] == "queued" else job_file(job["job_id"])
    temp = path.with_suffix(".tmp")
    try:
        temp.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
        os.replace(temp, path)
    except OSError as error:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise StateWriteError("Cannot persist the Gemini job. Check the local state directory.") from error
    if path != waiting:
        # Commit the real record first. Even after a crash it always wins on restart.
        waiting.unlink(missing_ok=True)
        if job["status"] in TERMINAL or job.get("conversation"):
            checkpoint_file(job["job_id"]).unlink(missing_ok=True)


def address_key(address):
    return hashlib.sha256(address.encode("utf-8", "surrogatepass")).hexdigest() if address else ""


def scan_jobs():
    """Skip only unchanged terminal files. The index never holds prompts or replies."""
    if not STATE.is_dir():
        return None, {}
    index = STATE / "history-index.json"
    try:
        cached = json.loads(index.read_bytes())
        if not isinstance(cached, dict):
            cached = {}
    except (OSError, ValueError, RecursionError):
        cached = {}
    history = {}
    active = None
    # Windows supplies size and timestamps with the directory listing.
    with os.scandir(STATE) as entries:
        for entry in entries:
            if not re.fullmatch(r"gd-[0-9a-f]{32}\.json", entry.name):
                continue
            key = entry.name[:-5]
            stat = entry.stat()
            signature = [stat.st_mtime_ns, stat.st_size]
            previous = cached.get(key)
            if (isinstance(previous, list) and len(previous) == 3 and previous[:2] == signature
                    and isinstance(previous[2], str) and (not previous[2] or re.fullmatch("[0-9a-f]{64}", previous[2]))):
                history[key] = previous
            else:
                try:
                    job = load_record(Path(entry.path), key)
                except InvalidRecord:
                    continue
                if job["status"] not in TERMINAL:
                    if active is None:
                        active = job
                    continue
                history[key] = [*signature, address_key(job.get("conversation"))]
    if history != cached:
        # An index write failure affects only the cost of the next scan.
        try:
            temp = index.with_suffix(".tmp")
            temp.write_text(json.dumps(history, separators=(",", ":")), encoding="utf-8")
            os.replace(temp, index)
        except OSError:
            pass
    return active, history


def active_job():
    return scan_jobs()[0]


def address_was_used(address):
    with queue_lock():
        _, history = scan_jobs()
        fingerprint = address_key(address)
        return any(row[2] == fingerprint for row in history.values())


def expire_waiting(job):
    if job["status"] == "queued" and time.time_ns() - job["queued_ns"] >= QUEUE_TTL * 10**9:
        job.update(status="failed", reason="queue_expired",
                   message="Queue wait expired before submission. No prompt was sent.")
        job.pop("prompt")
        save_job(job)
    return job


def waiting_jobs():
    """Call under queue_lock. An abandoned, unsent request cannot run hours later."""
    waiting = []
    for path in STATE.glob("pending-gd-*.json"):
        key = path.stem.removeprefix("pending-")
        if not re.fullmatch(r"gd-[0-9a-f]{32}", key):
            continue
        if job_file(key).exists():
            path.unlink(missing_ok=True)
            continue
        try:
            job = load_record(path, key, pending=True)
        except InvalidRecord:
            continue
        if expire_waiting(job)["status"] == "queued":
            waiting.append(job)
    return sorted(waiting, key=lambda item: (item["queued_ns"], item["job_id"]))


def public_job(job):
    fields = ("job_id", "status", "mode", "reason", "message", "requested_model", "selected_model")
    if job["status"] == "completed":
        fields += ("answer",)
    result = {key: job[key] for key in fields if key in job}
    if job.get("selected_model") in MODEL_PRESETS:
        result["reasoning_preset"] = MODEL_PRESETS[job["selected_model"]]
    return result


def snapshot(job_id):
    """Report only the caller's job. Never expose the answer or title of the blocker."""
    with queue_lock():
        waiting = waiting_jobs()
        job = public_job(read_job(job_id))
        if job["status"] == "queued":
            job["queue_position"] = [j["job_id"] for j in waiting].index(job_id) + 1
            active = active_job()
            if active:
                job["waiting_for"] = active["status"]
            job["message"] = "Waiting for Gemini. Poll this job ID with get_job in a few seconds. Do not resubmit."
        elif job["status"] == "submitting":
            job["message"] = "Submission in progress. Poll this job ID with get_job. Do not resubmit."
        return job


def release_changed_session(observed):
    if observed["status"] == "session_changed":
        return {"status": "detached", "reason": "session_changed",
                "message": "The previous Gemini conversation could not be recovered. Local tracking was automatically released; the original request may still execute in Gemini."}
    return observed


def check_chat_progress(job, observed):
    """Only an empty chat shell can time out. Never infer that Google stopped it."""
    empty = observed.pop("awaiting_conversation", False)
    if (not empty or job["mode"] != "chat" or job.get("conversation") or observed.get("conversation")
            or observed["status"] != "running" or job.get("saw_progress")):
        job.pop("empty_since_ns", None)
        job.pop("empty_checks", None)
        if observed["status"] == "running" and not empty:
            job["saw_progress"] = True
        return observed
    now = time.time_ns()
    since = job.setdefault("empty_since_ns", now)
    job["empty_checks"] = job.get("empty_checks", 0) + 1
    if job["empty_checks"] >= 3 and now - since >= EMPTY_CHAT_TIMEOUT * 10**9:
        return {"status": "detached", "reason": "no_conversation",
                "message": "No chat address or response body appeared for two minutes. Tracking released. Gemini may still process the original request. Do not resend it automatically."}
    return observed


POLL_STATES = {"running", "completed", "needs_confirmation", "unavailable", "session_changed", "detached", "error"}
ACTION_STATES = {
    "submit": {"running", "completed", "needs_confirmation", "submission_unknown", "error"},
    "poll": POLL_STATES,
    "stop": POLL_STATES | {"cancelled", "cancellation_pending"},
    "confirm_task_onboarding": {"running", "error"},
}


class UnverifiedConversation(DesktopError):
    pass


def check_first_address(job, address):
    # The worker checkpoints the previous view immediately before it clicks Send.
    # A lost process may have left the old question and its Copy button visible.
    path = checkpoint_file(job["job_id"])
    if path.exists():
        try:
            previous = json.loads(path.read_text(encoding="utf-8-sig"))["previous"]
        except (KeyError, ValueError, TypeError, RecursionError):
            raise UnverifiedConversation("Invalid send checkpoint.") from None
        if not isinstance(previous, str) or (previous and previous == address):
            raise UnverifiedConversation("The view still shows the previous conversation.")
    elif job.get("expect_checkpoint"):
        raise UnverifiedConversation("The send attempt was interrupted before it could be verified.")
    if address_was_used(address):
        raise UnverifiedConversation("This conversation already belongs to an earlier job.")


def retry_identity(job):
    now = time.time_ns()
    since = job.setdefault("identity_since_ns", now)
    job["identity_checks"] = job.get("identity_checks", 0) + 1
    if job["identity_checks"] >= 3 and now - since >= IDENTITY_GRACE * 10**9:
        return release_changed_session({"status": "session_changed"})
    return {"status": "unavailable",
            "message": "Waiting for a distinct Gemini conversation. Poll the same job ID. Do not resend."}


def job_action(job, action, **arguments):
    """Worker IPC may report progress, never replace a job's local identity or input."""
    if action == "submit":
        arguments["job_id"] = job["job_id"]
        if job.get("requested_model"):
            arguments["model"] = job["requested_model"]
    reply = desktop(action, **arguments)
    if action == "submit":
        # The worker returned. A crash before this point leaves the durable guard set.
        job.pop("expect_checkpoint", None)
    status = reply.get("status") if isinstance(reply, dict) else None
    if not isinstance(status, str) or status not in ACTION_STATES[action]:
        raise DesktopError(f"Unexpected worker response during {action}. Keep the original job ID.")
    result = {"status": status}
    if (action == "submit" and job.get("requested_model")
            and status in ("running", "completed", "needs_confirmation")
            and reply.get("selected_model") != job["requested_model"]):
        raise DesktopError("Gemini did not report the verified requested model. Keep tracking this job.")
    if action == "submit" and reply.get("selected_model") in MODEL_PRESETS:
        result["selected_model"] = reply["selected_model"]
    for key in ("message", "reason"):
        if isinstance(reply.get(key), str):
            result[key] = reply[key]
    address = reply.get("conversation", "")
    if not isinstance(address, str) or (address and job.get("conversation") and address != job["conversation"]):
        raise DesktopError("Worker reported a different conversation. Tracking retained.")
    if status in ("completed", "cancelled") and job.get("conversation") and not address:
        raise DesktopError("The last worker result omitted the saved conversation. Tracking retained.")
    if not job.get("conversation") and status in {"completed", "running", "needs_confirmation"}:
        if address:
            check_first_address(job, address)
        elif status == "completed" and (job.get("unconfirmed_send") or checkpoint_file(job["job_id"]).exists()):
            raise UnverifiedConversation("The repeated prompt has no verified new address.")
    if address and status in {"running", "completed", "needs_confirmation", "cancelled", "cancellation_pending"}:
        result["conversation"] = address
    if status == "completed":
        answer = reply.get("answer")
        if not isinstance(answer, str) or not answer.strip():
            raise DesktopError("Worker reported completion without an answer. Tracking retained.")
        result["answer"] = answer
    if status == "running" and reply.get("awaiting_conversation") is True:
        result["awaiting_conversation"] = True
    return result


def refresh(job):
    if job["status"] in TERMINAL:
        return job
    if job["status"] in {"submitting", "submission_unknown"} and not job.get("conversation"):
        job["unconfirmed_send"] = True
    try:
        observed = job_action(job, "poll", prompt=job["prompt"], mode=job["mode"], conversation=job.get("conversation", ""))
    except UnverifiedConversation:
        observed = retry_identity(job)
    except (RuntimeError, subprocess.SubprocessError, OSError) as error:
        observed = {"status": "unavailable", "message": str(error)}
    if observed["status"] == "error":
        observed["status"] = "unavailable"
    observed = check_chat_progress(job, observed)
    job.pop("message", None)
    job.update(release_changed_session(observed))
    if job.get("conversation") or job["status"] in TERMINAL:
        for key in ("unconfirmed_send", "expect_checkpoint", "identity_checks", "identity_since_ns"):
            job.pop(key, None)
    if job["status"] in TERMINAL:
        job.pop("prompt", None)
    with queue_lock():
        save_job(job)
    return job


def choose_model(model=None, reasoning_effort=None):
    if model is not None and not isinstance(model, str):
        raise DesktopError("model must be a Gemini model mode ID.")
    if reasoning_effort is not None and not isinstance(reasoning_effort, str):
        raise DesktopError("reasoning_effort must be a Gemini reasoning preset.")
    selected = MODEL_ALIASES.get(model, model.lower()) if model else None
    if selected and selected not in MODEL_PRESETS:
        raise DesktopError("Unknown Gemini model mode. Use list_models to inspect current modes.")
    if reasoning_effort:
        from_effort = EFFORT_PRESETS.get(reasoning_effort.lower())
        if not from_effort:
            raise DesktopError("Unsupported Gemini reasoning preset. Available presets: auto, everyday, deep, complex.")
        if selected and selected != from_effort:
            raise DesktopError("Gemini uses one combined mode; the requested model and reasoning preset conflict.")
        selected = from_effort
    return selected


def list_models():
    try:
        with desktop_lock(timeout=0):
            result = desktop("list_models")
    except DesktopBusy:
        return {"status": "busy", "version": VERSION, "message": "Gemini is processing another bridge action; retry the catalog."}
    result["version"] = VERSION
    if result.get("status") == "ready":
        entries = result.get("models", [])
        result["models"] = [{**entry, "reasoning_preset": MODEL_PRESETS[entry["id"]],
                             "access_status": "selected" if entry.get("selected") else "verify_on_selection"}
                            for entry in entries if isinstance(entry, dict) and entry.get("id") in MODEL_PRESETS]
        result["independent_reasoning_effort"] = False
        result["reasoning_effort_aliases"] = {key: model for key, model in EFFORT_PRESETS.items()
                                               if any(entry["id"] == model and entry.get("enabled") for entry in result["models"])}
    return result


def start(mode, prompt, model=None, reasoning_effort=None):
    if not isinstance(prompt, str) or not prompt.strip():
        raise DesktopError("Provide a nonempty prompt.")
    try:
        prompt.encode("utf-8")
    except UnicodeEncodeError:
        raise DesktopError("The prompt contains malformed Unicode characters.") from None
    if mode not in ("chat", "task"):
        raise DesktopError("Choose chat or task mode.")
    selected = choose_model(model, reasoning_effort)
    prompt = prompt.replace("\r\n", "\n").replace("\r", "\n")
    with queue_lock():
        waiting = waiting_jobs()
        active = active_job()
        for item in [active, *waiting]:
            if item and item["mode"] == mode and item["prompt"] == prompt and item.get("requested_model") == selected:
                job_id = item["job_id"]
                break
        else:
            job_id = "gd-" + uuid.uuid4().hex
            stamp = max(time.time_ns(), waiting[-1]["queued_ns"] + 1 if waiting else 0)
            save_job({"job_id": job_id, "mode": mode, "prompt": prompt,
                      "status": "queued", "queued_ns": stamp, "requested_model": selected})
    return get_job(job_id)


def advance(job_id):
    """Under desktop_lock, refresh at most one running job and submit at most one."""
    with queue_lock():
        target = expire_waiting(read_job(job_id))
        active = active_job() if target["status"] == "queued" else target
    if active:
        # Also recovers 'submitting' after a process exit by polling, never replaying.
        active = refresh(active)
        if active["job_id"] == job_id or active["status"] not in TERMINAL:
            return
    with queue_lock():
        waiting = waiting_jobs()
        if not waiting or active_job() or read_job(job_id)["status"] != "queued":
            return
        job = expire_waiting(waiting[0])
        if job["status"] != "queued":
            return
        job["status"] = "submitting"
        job["expect_checkpoint"] = True
        save_job(job)
    try:
        result = job_action(job, "submit", mode=job["mode"], prompt=job["prompt"])
    except (RuntimeError, subprocess.SubprocessError, OSError) as error:
        result = {"status": "submission_unknown", "message": str(error)}
    if result["status"] == "error":
        result["status"] = "failed"
    job.update(result)
    if job["status"] in TERMINAL:
        job.pop("prompt", None)
    with queue_lock():
        save_job(job)


def get_job(job_id):
    # A previously durable ID remains the only safe way to recover after a
    # failed commit. In particular, the Send click may already have happened.
    job_file(job_id)
    try:
        return poll_saved_job(job_id)
    except StateWriteError:
        return {"job_id": job_id, "status": "unavailable", "reason": "state_write_failed",
                "message": "Could not update local tracking. Keep this job ID and poll again. Do not resend."}


def poll_saved_job(job_id):
    with queue_lock():
        job = expire_waiting(read_job(job_id))
        if job["status"] in TERMINAL:
            return public_job(job)
    try:
        with desktop_lock(timeout=0):
            advance(job_id)
    except DesktopBusy:
        pass
    return snapshot(job_id)


def release_waiting(job_id, status):
    with queue_lock():
        job = expire_waiting(read_job(job_id))
        if job["status"] in TERMINAL:
            return public_job(job)
        if job["status"] == "queued":
            job.update(status=status, message="Removed from the local queue. No prompt was sent.")
            job.pop("prompt")
            save_job(job)
            return public_job(job)


def stop_job(job_id):
    if result := release_waiting(job_id, "cancelled"):
        return result
    with desktop_lock():
        job = read_job(job_id)
        if job["status"] in TERMINAL:
            return public_job(job)
        if not job.get("conversation"):
            job = refresh(job)
            if job["status"] not in ("running", "cancellation_pending"):
                return public_job(job)
            if not job.get("conversation"):
                return {**public_job(job), "message": "No verified conversation address. Stop was not clicked."}
        result = job_action(job, "stop", mode=job["mode"], prompt=job["prompt"], conversation=job.get("conversation", ""))
        if result["status"] == "error":
            raise DesktopError(result.get("message", "Gemini stop failed."))
        job.update(release_changed_session(result))
        if job["status"] in TERMINAL:
            job.pop("prompt", None)
        with queue_lock():
            save_job(job)
        return public_job(job)


def detach_job(job_id):
    if result := release_waiting(job_id, "detached"):
        return result
    with desktop_lock(), queue_lock():
        job = read_job(job_id)
        if job["status"] in TERMINAL:
            return public_job(job)
        job.update(status="detached", message="Local tracking released. The original Gemini request may still execute.")
        job.pop("prompt", None)
        save_job(job)
        return public_job(job)


def confirm_task_onboarding(job_id):
    """Approve only the known first-use disclosure, on an explicit user request."""
    with desktop_lock():
        job = read_job(job_id)
        if job["mode"] != "task" or job["status"] != "needs_confirmation":
            raise DesktopError("This job is not waiting for task onboarding confirmation.")
        result = job_action(job, "confirm_task_onboarding", prompt=job["prompt"])
        if result["status"] != "running":
            raise DesktopError(result.get("message", "The exact task onboarding dialog was not confirmed."))
        job.pop("message", None)
        job.update(result)
        with queue_lock():
            save_job(job)
        return public_job(job)


def status():
    try:
        with desktop_lock(timeout=0):
            result = desktop("status")
    except DesktopBusy:
        result = {"status": "busy", "busy": True, "message": "Another call is using Gemini. You can enqueue work or poll by ID."}
    result["version"] = VERSION
    with queue_lock():
        result["queue_length"] = len(waiting_jobs())
        active = active_job()
        if active:
            result["active_job"] = {key: active[key] for key in ("job_id", "mode", "status")}
        return result


def authorize():
    with desktop_lock():
        return desktop("authorize")


def shutdown(force=False):
    """Close an idle isolated app explicitly; never close the user's ordinary app."""
    with desktop_lock():
        with queue_lock():
            if active_job() or waiting_jobs():
                raise DesktopError("Finish or release all outstanding jobs before shutting down Gemini.")
        if gemini_windows("Default"):
            raise DesktopError("Gemini is open on the ordinary desktop; refusing to close it.")
        windows = gemini_windows(DESKTOP_NAME)
        if not windows:
            return {"status": "stopped"}
        if len(windows) != 1:
            raise DesktopError("Unexpected number of isolated Gemini windows.")
        result = desktop("shutdown")
        if result["status"] != "shutdown_requested":
            return result
        for _ in range(10):
            if not gemini_windows(DESKTOP_NAME):
                return {"status": "stopped"}
            time.sleep(0.5)
        if force:
            terminate_isolated_gemini(windows[0]["pid"])
            return {"status": "stopped", "message": "The idle isolated Gemini process was explicitly terminated."}
        return {"status": "shutdown_pending", "message": "Gemini remained running after its close request. Use shutdown --force only if you want to terminate the idle isolated instance."}


def chat(prompt, timeout_seconds=45, *, interrupt=None, model=None, reasoning_effort=None):
    if type(timeout_seconds) is not int or not 0 <= timeout_seconds <= 240:
        raise DesktopError("timeout_seconds must be between 0 and 240.")
    deadline = time.monotonic() + timeout_seconds
    job = start("chat", prompt, model, reasoning_effort)
    # A single isolated view has only one active chat. Duplicate calls can use
    # its ID immediately instead of filling every MCP thread with sleeping polls.
    if not timeout_seconds or not CHAT_WAITER.acquire(blocking=False):
        return job
    try:
        while job["status"] in ("running", "submission_unknown", "unavailable") and time.monotonic() < deadline:
            delay = min(3, max(0, deadline - time.monotonic()))
            if interrupt is None:
                time.sleep(delay)
            elif interrupt.wait(delay):
                break
            if time.monotonic() >= deadline:
                break
            job = get_job(job["job_id"])
        return job
    finally:
        CHAT_WAITER.release()


PROMPT = {"type": "string", "minLength": 1}
MODEL = {"type": "string", "enum": list(MODEL_PRESETS), "description": "Gemini's combined model mode; discover live availability with list_models."}
EFFORT = {"type": "string", "enum": list(EFFORT_PRESETS), "description": "Gemini mode alias, not an independent reasoning budget. auto/everyday/deep/complex correspond to auto/helium/neon/carbon."}
TOOLS = [
    {"name": "status", "description": "Check Gemini on its dedicated invisible Windows desktop, including sign-in state, without accessing the user's main desktop.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
     "annotations": {"readOnlyHint": True}},
    {"name": "list_models", "description": "Inspect the real model mode selector on the invisible Gemini desktop. Returns currently available modes and reasoning presets.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}, "annotations": {"readOnlyHint": True}},
    {"name": "authorize", "description": "Start the official Gemini Google sign-in in the default browser. This is the only operation permitted to open a login browser; invoke only when the user explicitly authorizes this one-time browser action.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "chat", "description": "Ask Gemini Desktop in chat mode. If queued or still running, poll get_job with the returned ID. Do not resubmit.",
     "inputSchema": {"type": "object", "properties": {"prompt": PROMPT,
         "model": MODEL, "reasoning_effort": EFFORT,
         "timeout_seconds": {"type": "integer", "minimum": 0, "maximum": 240, "default": 45}},
         "required": ["prompt"], "additionalProperties": False}},
    {"name": "start_task", "description": "Submit a Gemini Desktop Task. Keep polling the returned job ID even when queued. Do not resubmit.",
     "inputSchema": {"type": "object", "properties": {"prompt": PROMPT, "model": MODEL, "reasoning_effort": EFFORT}, "required": ["prompt"], "additionalProperties": False}},
    {"name": "get_job", "description": "Poll the returned job ID every few seconds. Polling queued jobs advances the queue in order. An unrecoverable conversation is detached locally without approval.",
     "inputSchema": {"type": "object", "properties": {"job_id": {"type": "string"}}, "required": ["job_id"], "additionalProperties": False}},
    {"name": "stop_job", "description": "Stop the matching Gemini Desktop job only when the user requests cancellation.",
     "inputSchema": {"type": "object", "properties": {"job_id": {"type": "string"}}, "required": ["job_id"], "additionalProperties": False}},
    {"name": "detach_job", "description": "Release local tracking of a stalled job without claiming that the remote Gemini request stopped. Use only on explicit user request.",
     "inputSchema": {"type": "object", "properties": {"job_id": {"type": "string"}}, "required": ["job_id"], "additionalProperties": False}},
    {"name": "confirm_task_onboarding", "description": "After the user explicitly accepts Gemini Task's first-use disclosure about connected apps and possible third-party data sharing, confirm only that exact onboarding dialog for the named job. Does not approve any task-specific permission or action.",
     "inputSchema": {"type": "object", "properties": {"job_id": {"type": "string"}}, "required": ["job_id"], "additionalProperties": False}},
]


def call_tool(name, arguments, interrupt=None):
    if name == "status":
        return status()
    if name == "list_models":
        return list_models()
    if name == "authorize":
        return authorize()
    if name == "chat":
        return chat(arguments["prompt"], arguments.get("timeout_seconds", 45), interrupt=interrupt,
                    model=arguments.get("model"), reasoning_effort=arguments.get("reasoning_effort"))
    if name == "start_task":
        return start("task", arguments["prompt"], arguments.get("model"), arguments.get("reasoning_effort"))
    if name == "get_job":
        return get_job(arguments["job_id"])
    if name == "stop_job":
        return stop_job(arguments["job_id"])
    if name == "detach_job":
        return detach_job(arguments["job_id"])
    if name == "confirm_task_onboarding":
        return confirm_task_onboarding(arguments["job_id"])
    raise DesktopError(f"Unknown tool: {name}")


def respond(request, interrupt=None):
    if "id" not in request:
        return None
    response = {"jsonrpc": "2.0", "id": request["id"]}
    method = request.get("method")
    params = request.get("params", {})
    if method == "initialize":
        response["result"] = {"protocolVersion": params.get("protocolVersion", "2025-11-25"),
                              "capabilities": {"tools": {}},
                              "serverInfo": {"name": "gemini-desktop-bridge", "version": VERSION}}
    elif method == "ping":
        response["result"] = {}
    elif method == "tools/list":
        response["result"] = {"tools": TOOLS}
    elif method == "tools/call":
        try:
            result = call_tool(params["name"], params.get("arguments", {}), interrupt)
        except (RuntimeError, OSError, KeyError, ValueError, TypeError, subprocess.SubprocessError) as error:
            result = {"status": "error", "message": str(error)}
        response["result"] = {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                              "isError": result.get("status") in {"error", "failed"}}
    else:
        response["error"] = {"code": -32601, "message": "Method unavailable"}
    return response


def serve():
    sys.stdin.reconfigure(encoding="utf-8", errors="strict")
    sys.stdout.reconfigure(encoding="utf-8", errors="strict")
    output = threading.Lock()

    pending = {}
    pending_lock = threading.Lock()

    def dispatch(request, interrupt=None):
        key = request["id"]
        if interrupt is not None:
            with pending_lock:
                if pending.get(key) is not interrupt:
                    return
        try:
            reply = respond(request, interrupt)
        except Exception:
            reply = {"jsonrpc": "2.0", "id": request.get("id"),
                     "error": {"code": -32603, "message": "Gemini bridge request failed."}}
        if interrupt is not None:
            with pending_lock:
                if pending.get(key) is not interrupt:
                    return
                del pending[key]
        if reply is not None:
            with output:
                print(json.dumps(reply, ensure_ascii=True), flush=True)

    # A long chat wait must not block pings, status or polling from another window.
    with ThreadPoolExecutor(max_workers=6) as pool:
        try:
            for line in sys.stdin:
                try:
                    request = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(request, dict):
                    continue
                if request.get("method") == "notifications/cancelled":
                    params = request.get("params")
                    key = params.get("requestId") if isinstance(params, dict) else None
                    if type(key) in (str, int):
                        with pending_lock:
                            event = pending.pop(key, None)
                            if event is not None:
                                event.set()
                    continue
                key = request.get("id")
                if type(key) not in (str, int):
                    continue
                if request.get("method") == "tools/call":
                    with pending_lock:
                        if key in pending:
                            continue
                        interrupt = pending[key] = threading.Event()
                    pool.submit(dispatch, request, interrupt)
                else:
                    dispatch(request)
        finally:
            # Stop local polling before joining workers. Remote jobs stay retrievable.
            with pending_lock:
                for event in pending.values():
                    event.set()


def main():
    if len(sys.argv) == 1:
        serve()
        return
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    commands.add_parser("models")
    commands.add_parser("authorize")
    shutdown_parser=commands.add_parser("shutdown")
    shutdown_parser.add_argument("--force", action="store_true", help="Terminate only the idle isolated Gemini process if normal close leaves it running.")
    for name in ("chat", "task"):
        sub = commands.add_parser(name)
        prompt = sub.add_mutually_exclusive_group(required=True)
        prompt.add_argument("--prompt")
        prompt.add_argument("--prompt-file", type=Path)
        sub.add_argument("--model", choices=MODEL_PRESETS)
        sub.add_argument("--reasoning-effort", choices=EFFORT_PRESETS)
        if name == "chat":
            sub.add_argument("--timeout", type=int, default=45)
    commands.add_parser("get").add_argument("job_id")
    commands.add_parser("stop").add_argument("job_id")
    commands.add_parser("detach").add_argument("job_id")
    commands.add_parser("confirm-task-onboarding").add_argument("job_id")
    args = parser.parse_args()
    try:
        if args.command == "status":
            result = status()
        elif args.command == "models":
            result = list_models()
        elif args.command == "authorize":
            result = authorize()
        elif args.command == "shutdown":
            result = shutdown(args.force)
        elif args.command == "get":
            result = get_job(args.job_id)
        elif args.command == "stop":
            result = stop_job(args.job_id)
        elif args.command == "detach":
            result = detach_job(args.job_id)
        elif args.command == "confirm-task-onboarding":
            result = confirm_task_onboarding(args.job_id)
        else:
            prompt = args.prompt if args.prompt is not None else args.prompt_file.read_text(encoding="utf-8-sig")
            result = (chat(prompt, args.timeout, model=args.model, reasoning_effort=args.reasoning_effort)
                      if args.command == "chat" else start("task", prompt, args.model, args.reasoning_effort))
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as error:
        result = {"status": "error", "message": str(error)}
    print(json.dumps(result, ensure_ascii=False))
    if result.get("status") in {"error", "failed"}:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
