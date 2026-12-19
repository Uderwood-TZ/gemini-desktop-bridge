---
name: gemini-desktop-bridge
description: Delegate a question or task to the signed-in Gemini for Windows application through a local MCP bridge on a dedicated, non-input Windows desktop.
---

Use `status` to check the isolated app and account. Use `chat` for a normal conversation or `start_task` for Gemini Tasks. Keep the returned job ID and use `get_job` to poll the actual response. A chat can also return a running job ID when its wait period expires. Use `stop_job` when the user requests a cancellation. Use `detach_job` only if the user explicitly wants to release local tracking of a stalled job; explain that remote execution may continue.

Always use the isolated local app. The bridge must refuse to operate on the ordinary input desktop or switch desktops. Every Codex conversation shares the app's login session; do not reauthorize solely because a new Codex conversation starts. Send only the prompt and context the user authorized sharing. The bridge creates a new Gemini conversation and tracks one outstanding job at a time.

If status is `needs_login`, explain that Google may request one-time sign-in. Call `authorize` only after the user explicitly permits the official sign-in page to open in their default browser. If it remains pending, the initial setup guide explains the one-time manual sign-in procedure. Never request passwords, cookies, authorization codes, or session files in chat.

If the initial Task disclosure appears, summarize its use of connected applications and potential data sharing with third parties. Call `confirm_task_onboarding` only after the user explicitly accepts that known first-use disclosure. This tool cannot approve task-specific permissions or actions. Report other confirmation requests to the user without switching the desktop or granting new permissions.

Never delegate activities intended to manipulate the user's visible desktop. If a submission is uncertain, inspect its existing job before retrying. Distinguish directly retrieved Gemini results from the assistant's own work.
