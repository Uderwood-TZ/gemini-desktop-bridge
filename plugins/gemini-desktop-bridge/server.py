"""CLI and MCP tools for the signed-in Windows Gemini desktop application."""

import argparse
from contextlib import contextmanager
import json
import msvcrt
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import uuid

from isolation import DESKTOP_NAME, IsolatedDesktop, gemini_windows, input_desktop_name, terminate_isolated_gemini


PLUGIN = Path(__file__).resolve().parent
STATE = Path(os.environ.get("GEMINI_DESKTOP_BRIDGE_STATE_DIR",
                            str(Path(os.environ["LOCALAPPDATA"]) / "GeminiDesktopBridge" / "state")))
VERSION = "1.3.0"
TERMINAL = {"completed", "failed", "cancelled", "detached"}


class DesktopError(RuntimeError):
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
        reply = json.loads(result_file.read_text(encoding="utf-8"))
        if not isinstance(reply, dict) or "status" not in reply:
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
            process = desk.launch([app, "--force-renderer-accessibility"], app.parent)
            process.close()
            time.sleep(1)
            reply = worker(desk, action, arguments)
        if gemini_windows("Default") or input_desktop_name() == DESKTOP_NAME:
            raise DesktopError("Gemini exited the isolation guarantee. No main-desktop control was attempted.")
        return reply


@contextmanager
def desktop_lock():
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / "desktop.lock").open("a+b") as lock:
        if lock.seek(0, 2) == 0:
            lock.write(b"\0")
            lock.flush()
        deadline = time.monotonic() + 30
        while True:
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise DesktopError("Another Gemini desktop operation is still in progress.") from None
                time.sleep(0.15)
        try:
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def job_file(job_id):
    if not isinstance(job_id, str) or not re.fullmatch(r"gd-[0-9a-f]{32}", job_id):
        raise DesktopError("Invalid Gemini Desktop job ID.")
    return STATE / (job_id + ".json")


def read_job(job_id):
    path = job_file(job_id)
    if not path.exists():
        raise DesktopError("Gemini Desktop job ID not found.")
    return json.loads(path.read_text(encoding="utf-8"))


def save_job(job):
    path = job_file(job["job_id"])
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, path)


def active_job():
    for path in STATE.glob("gd-*.json"):
        job = json.loads(path.read_text(encoding="utf-8"))
        if job["status"] not in TERMINAL:
            return job
    return None


def public_job(job):
    return {key: value for key, value in job.items() if key not in {"prompt", "conversation"}}


def release_changed_session(observed):
    if observed["status"] == "session_changed":
        return {"status": "detached", "reason": "session_changed",
                "message": "The previous Gemini conversation could not be recovered. Local tracking was automatically released; the original request may still execute in Gemini."}
    return observed


def refresh(job):
    if job["status"] in TERMINAL:
        return job
    try:
        observed = desktop("poll", prompt=job["prompt"], mode=job["mode"], conversation=job.get("conversation", ""))
    except (DesktopError, subprocess.SubprocessError, OSError) as error:
        observed = {"status": "unavailable", "message": str(error)}
    if observed["status"] == "error":
        observed["status"] = "unavailable"
    job.pop("message", None)
    job.update(release_changed_session(observed))
    if job["status"] in TERMINAL:
        job.pop("prompt", None)
    save_job(job)
    return job


def start(mode, prompt):
    if not isinstance(prompt, str) or not prompt.strip():
        raise DesktopError("Provide a nonempty prompt.")
    try:
        prompt.encode("utf-8")
    except UnicodeEncodeError:
        raise DesktopError("The prompt contains malformed Unicode characters.") from None
    if mode not in ("chat", "task"):
        raise DesktopError("Choose chat or task mode.")
    with desktop_lock():
        while active := active_job():
            same_request = active["mode"] == mode and active.get("prompt") == prompt
            active = refresh(active)
            # A retried call can race with the original answer becoming visible.
            if same_request and active["status"] in {"running", "completed", "detached", "submission_unknown"}:
                return public_job(active)
            if active["status"] not in TERMINAL:
                raise DesktopError(f"Gemini Desktop already has active {active['mode']} job {active['job_id']}. Check it before submitting another prompt.")
        job = {"job_id": "gd-" + uuid.uuid4().hex, "mode": mode,
               "status": "submitting", "prompt": prompt}
        save_job(job)
        try:
            result = desktop("submit", mode=mode, prompt=prompt)
        except (DesktopError, subprocess.SubprocessError, OSError) as error:
            result = {"status": "submission_unknown", "message": str(error)}
        if result["status"] == "error":
            result["status"] = "failed"
        job.update(result)
        if job["status"] in TERMINAL:
            job.pop("prompt", None)
        save_job(job)
        return public_job(job)


def get_job(job_id):
    with desktop_lock():
        return public_job(refresh(read_job(job_id)))


def stop_job(job_id):
    with desktop_lock():
        job = read_job(job_id)
        if job["status"] in TERMINAL:
            return public_job(job)
        result = desktop("stop", mode=job["mode"], prompt=job["prompt"], conversation=job.get("conversation", ""))
        if result["status"] == "error":
            raise DesktopError(result.get("message", "Gemini stop failed."))
        job.update(release_changed_session(result))
        if job["status"] in TERMINAL:
            job.pop("prompt", None)
        save_job(job)
        return public_job(job)


def detach_job(job_id):
    with desktop_lock():
        job = read_job(job_id)
        if job["status"] in TERMINAL:
            return public_job(job)
        result = desktop("detach", prompt=job["prompt"])
        if result["status"] != "detached":
            raise DesktopError(result.get("message", "Could not release local job tracking."))
        job.update(result)
        job.pop("prompt", None)
        save_job(job)
        return public_job(job)


def confirm_task_onboarding(job_id):
    """Approve only the known first-use disclosure, on an explicit user request."""
    with desktop_lock():
        job = read_job(job_id)
        if job["mode"] != "task" or job["status"] != "needs_confirmation":
            raise DesktopError("This job is not waiting for task onboarding confirmation.")
        result = desktop("confirm_task_onboarding", prompt=job["prompt"])
        if result["status"] != "running":
            raise DesktopError(result.get("message", "The exact task onboarding dialog was not confirmed."))
        job.pop("message", None)
        job.update(result)
        save_job(job)
        return public_job(job)


def status():
    with desktop_lock():
        result = desktop("status")
        active = active_job()
        if active:
            result["active_job"] = public_job(active)
        return result


def authorize():
    with desktop_lock():
        return desktop("authorize")


def shutdown(force=False):
    """Close an idle isolated app explicitly; never close the user's ordinary app."""
    with desktop_lock():
        if active_job():
            raise DesktopError("Finish or release the current job before shutting down Gemini.")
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


def chat(prompt, timeout_seconds=45):
    if not isinstance(timeout_seconds, int) or not 0 <= timeout_seconds <= 240:
        raise DesktopError("timeout_seconds must be between 0 and 240.")
    job = start("chat", prompt)
    deadline = time.monotonic() + timeout_seconds
    while job["status"] in ("running", "submission_unknown") and time.monotonic() < deadline:
        time.sleep(min(3, max(0, deadline - time.monotonic())))
        job = get_job(job["job_id"])
    return job


PROMPT = {"type": "string", "minLength": 1}
TOOLS = [
    {"name": "status", "description": "Check Gemini on its dedicated invisible Windows desktop, including sign-in state, without accessing the user's main desktop.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
     "annotations": {"readOnlyHint": True}},
    {"name": "authorize", "description": "Start the official Gemini Google sign-in in the default browser. This is the only operation permitted to open a login browser; invoke only when the user explicitly authorizes this one-time browser action.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "chat", "description": "Ask the real local Gemini Desktop in normal chat mode and return its answer or an active job ID. Automatically releases tracking if the previous conversation cannot be recovered.",
     "inputSchema": {"type": "object", "properties": {"prompt": PROMPT,
         "timeout_seconds": {"type": "integer", "minimum": 0, "maximum": 240, "default": 45}},
         "required": ["prompt"], "additionalProperties": False}},
    {"name": "start_task", "description": "Submit an actual Gemini Desktop task in Task mode; return a job ID for polling. Automatically releases tracking if the previous conversation cannot be recovered.",
     "inputSchema": {"type": "object", "properties": {"prompt": PROMPT}, "required": ["prompt"], "additionalProperties": False}},
    {"name": "get_job", "description": "Check a job and retrieve its actual completed answer. A conversation that cannot be recovered is automatically detached locally; no approval is needed for that recovery.",
     "inputSchema": {"type": "object", "properties": {"job_id": {"type": "string"}}, "required": ["job_id"], "additionalProperties": False}},
    {"name": "stop_job", "description": "Stop the matching Gemini Desktop job only when the user requests cancellation.",
     "inputSchema": {"type": "object", "properties": {"job_id": {"type": "string"}}, "required": ["job_id"], "additionalProperties": False}},
    {"name": "detach_job", "description": "Release local tracking of a stalled job without claiming that the remote Gemini request stopped. Use only on explicit user request.",
     "inputSchema": {"type": "object", "properties": {"job_id": {"type": "string"}}, "required": ["job_id"], "additionalProperties": False}},
    {"name": "confirm_task_onboarding", "description": "After the user explicitly accepts Gemini Task's first-use disclosure about connected apps and possible third-party data sharing, confirm only that exact onboarding dialog for the named job. Does not approve any task-specific permission or action.",
     "inputSchema": {"type": "object", "properties": {"job_id": {"type": "string"}}, "required": ["job_id"], "additionalProperties": False}},
]


def call_tool(name, arguments):
    if name == "status":
        return status()
    if name == "authorize":
        return authorize()
    if name == "chat":
        return chat(arguments["prompt"], arguments.get("timeout_seconds", 45))
    if name == "start_task":
        return start("task", arguments["prompt"])
    if name == "get_job":
        return get_job(arguments["job_id"])
    if name == "stop_job":
        return stop_job(arguments["job_id"])
    if name == "detach_job":
        return detach_job(arguments["job_id"])
    if name == "confirm_task_onboarding":
        return confirm_task_onboarding(arguments["job_id"])
    raise DesktopError(f"Unknown tool: {name}")


def respond(request):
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
            result = call_tool(params["name"], params.get("arguments", {}))
        except (DesktopError, OSError, KeyError, ValueError, subprocess.SubprocessError) as error:
            result = {"status": "error", "message": str(error)}
        response["result"] = {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                              "isError": result.get("status") in {"error", "failed"}}
    else:
        response["error"] = {"code": -32601, "message": "Method unavailable"}
    return response


def serve():
    sys.stdin.reconfigure(encoding="utf-8", errors="strict")
    sys.stdout.reconfigure(encoding="utf-8", errors="strict")
    for line in sys.stdin:
        try:
            request = json.loads(line)
        except ValueError:
            continue
        reply = respond(request)
        if reply is not None:
            print(json.dumps(reply, ensure_ascii=True), flush=True)


def main():
    if len(sys.argv) == 1:
        serve()
        return
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    commands.add_parser("authorize")
    shutdown_parser=commands.add_parser("shutdown")
    shutdown_parser.add_argument("--force", action="store_true", help="Terminate only the idle isolated Gemini process if normal close leaves it running.")
    for name in ("chat", "task"):
        sub = commands.add_parser(name)
        prompt = sub.add_mutually_exclusive_group(required=True)
        prompt.add_argument("--prompt")
        prompt.add_argument("--prompt-file", type=Path)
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
            result = chat(prompt, args.timeout) if args.command == "chat" else start("task", prompt)
    except (DesktopError, OSError, ValueError, subprocess.SubprocessError) as error:
        result = {"status": "error", "message": str(error)}
    print(json.dumps(result, ensure_ascii=False))
    if result.get("status") in {"error", "failed"}:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
