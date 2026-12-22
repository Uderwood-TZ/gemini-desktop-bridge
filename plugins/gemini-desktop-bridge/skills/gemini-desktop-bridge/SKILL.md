---
name: gemini-desktop-bridge
description: Delegate a question or task to the signed-in Gemini for Windows application through a local MCP bridge on a dedicated, non-input Windows desktop.
---

Use `status` to check the isolated app and account. Use `chat` for a normal conversation or `start_task` for Gemini Tasks. Keep the returned job ID and use `get_job` to poll the actual response. A chat can also return a running job ID when its wait period expires. If an old conversation cannot be recovered (`session_changed`), the bridge automatically releases its local tracking and returns `detached` with reason `session_changed`. Continue with the user's new prompt without asking for confirmation. The original Gemini request may still execute. For any other stalled job, use `detach_job` only when the user explicitly requests release; use `stop_job` when the user requests cancellation.

Always use the isolated local app. The bridge must refuse to operate on the ordinary input desktop or switch desktops. Every Codex conversation shares the app's login session; do not reauthorize solely because a new Codex conversation starts. Send only the prompt and context the user authorized sharing. The bridge creates a new Gemini conversation and tracks one outstanding job at a time.

If status shows `busy: true` but no `active_job`, submit the user's new prompt normally. The worker navigates away from the old busy view and verifies a fresh blank conversation before sending. No tracking-release confirmation is needed for this case.

If status is `needs_login`, explain that Google may request one-time sign-in. Call `authorize` only after the user explicitly permits the official sign-in page to open in their default browser. If it remains pending, the initial setup guide explains the one-time manual sign-in procedure. Never request passwords, cookies, authorization codes, or session files in chat.

If the initial Task disclosure appears, summarize its use of connected applications and potential data sharing with third parties. Call `confirm_task_onboarding` only after the user explicitly accepts that known first-use disclosure. This tool cannot approve task-specific permissions or actions. Report other confirmation requests to the user without switching the desktop or granting new permissions.

Never delegate activities intended to manipulate the user's visible desktop. If a submission is uncertain, inspect its existing job before retrying. Distinguish directly retrieved Gemini results from the assistant's own work.

<!-- Retrieval -->
For both chat and Task mode, keep polling the same job ID while it is `running` or `submission_unknown`. The worker checks the complete latest prompt and can reopen a saved conversation from Gemini's recent history. Allow loading to finish. Never resubmit a request just because a poll timed out. A `detached` record means local tracking ended and remote execution may continue. Proceed directly with a distinct new request.
