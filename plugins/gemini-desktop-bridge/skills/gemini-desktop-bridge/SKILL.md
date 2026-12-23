---
name: gemini-desktop-bridge
description: Delegate a question or task to the signed-in Gemini for Windows application through a local MCP bridge on a dedicated, non-input Windows desktop.
---

Use `status` to check the isolated app and account. Use `chat` for a normal conversation or `start_task` for Gemini Tasks. Keep the returned job ID and use `get_job` to poll the actual response. A chat can also return a running job ID when its wait period expires. If an old conversation cannot be recovered (`session_changed`), the bridge automatically releases its local tracking and returns `detached` with reason `session_changed`. Continue with the user's new prompt without asking for confirmation. The original Gemini request may still execute. For any other stalled job, use `detach_job` only when the user explicitly requests release; use `stop_job` when the user requests cancellation.

Always use the isolated local app. The bridge must refuse to operate on the ordinary input desktop or switch desktops. Every Codex conversation shares the app's login session. Do not reauthorize solely because a new Codex conversation starts. Send only the prompt and context the user authorized sharing. Multiple windows can enqueue jobs. One job uses the isolated Gemini view at a time.

When the user asks for a model or reasoning level, use `list_models` to read the actual isolated Gemini mode picker. Pass the selected `model` or corresponding `reasoning_effort` to `chat` or `start_task`. Gemini's choices are combined modes (Auto, Helium, Neon, Carbon), not independent reasoning budgets. Reject conflicting choices, and report subscription gates or a missing picker without silently substituting another model. Inspect `selected_model` in the result before claiming that the chosen mode was used.

If status shows `busy: true` but no `active_job`, submit the user's new prompt normally. The worker navigates away from the old busy view and verifies a fresh blank conversation before sending. No tracking-release confirmation is needed for this case.

If status is `needs_login`, explain that Google may request one-time sign-in. Call `authorize` only after the user explicitly permits the official sign-in page to open in their default browser. If it remains pending, the initial setup guide explains the one-time manual sign-in procedure. Never request passwords, cookies, authorization codes, or session files in chat.

If the initial Task disclosure appears, summarize its use of connected applications and potential data sharing with third parties. Call `confirm_task_onboarding` only after the user explicitly accepts that known first-use disclosure. This tool cannot approve task-specific permissions or actions. Report other confirmation requests to the user without switching the desktop or granting new permissions.

Never delegate activities intended to manipulate the user's visible desktop. If a submission is uncertain, inspect its existing job before retrying. Distinguish directly retrieved Gemini results from the assistant's own work.

<!-- Retrieval -->
After a send interruption, the bridge can withhold a previous answer even when the text matches. Continue polling your own job ID while a new conversation is being verified. Never issue a second send or a stop to resolve that wait. If a requested stop has no verified address, report that it has not been confirmed.

If the client stops waiting, keep the original job ID. A cancelled MCP call does not cancel queued or submitted work. After an inconsistent worker response, use `get_job` on that same ID. Never treat an empty or unverified reply as a completed answer.

If another window is busy, submit your own request once. In chat and Task mode, retain the returned job ID. Poll that ID with `get_job` every 3–5 seconds for `queued`, `submitting`, `running`, `submission_unknown` or a transient `unavailable`. Polling a queued ID advances work in order. If another window needs confirmation, leave its decision to that window. Do not cancel, detach or report another job as your result. A queued job expires unsent after 10 minutes. Report `queue_expired` and stop polling. Never resubmit just because a poll timed out.

The worker checks the complete latest prompt and can reopen a saved conversation from Gemini's recent history. A `detached` record means local tracking ended and remote execution may continue. A chat can return `no_conversation` after repeated checks find no address or response body for two minutes. Do not automatically resend that prompt. Proceed directly with a distinct new request.
