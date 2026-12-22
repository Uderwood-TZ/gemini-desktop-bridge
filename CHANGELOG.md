# Release notes · 版本更新

Each entry describes the behavior shipped in its Git tag. See [GitHub Releases](https://github.com/Uderwood-TZ/gemini-desktop-bridge/releases) for downloads.

## v1.4.0 — Multiple Codex windows, one Gemini queue

- Different prompts can wait in a shared FIFO queue. Each window can check its own position and retrieve its own answer. Identical outstanding requests in the same mode reuse one job ID.
- A busy desktop worker no longer holds up queue admission, cached results or status checks. MCP processes can handle other calls while chat waits.
- Polling a queued job advances the queue. Unsent requests expire after ten minutes. Cancelling a waiting job removes it locally. An interrupted submission is checked before any further action.
- Chat releases tracking if repeated checks find a busy, empty shell with no conversation address or answer for two minutes. It never retries the send automatically. The original request may still run in Gemini. This timeout excludes Tasks and confirmation prompts.
- Responses must follow the latest question and have a completion control outside the body. Malformed history files are preserved and skipped. Detaching no longer navigates Gemini.

**中文**　多窗口可以同时提交，后台按顺序处理。每个窗口凭原任务号查询，重复请求合并，排队超过十分钟仍未发送的请求会过期。普通对话连续两分钟多次检查都只有忙碌标志、没有会话地址或正文时，插件会解除本地跟踪，避免队列一直卡住。原请求可能仍在运行，插件不会自动重发。另修复旧回答串入新问题、代码块复制按钮触发提前完成、历史记录损坏阻塞调用等问题。

[Compare v1.3.0 → v1.4.0](https://github.com/Uderwood-TZ/gemini-desktop-bridge/compare/v1.3.0...v1.4.0)

## v1.3.0 — Full prompts and conversation recovery

- Verify the complete latest question, including collapsed paragraphs and multiline text. A truncated screen-reader preview no longer decides whether a conversation matches.
- Retry while Gemini loads. When an idle view has an empty composer, reopen a matching saved address from recent conversations and check the prompt again.
- Reuse the same job when a retry coincides with the original answer becoming available. Add synthetic accessibility tests for long prompts and similar question prefixes.

**中文**　改用完整提问正文核对长问题和多行文本。页面加载时自动重试，必要时从近期记录按地址找回会话。重复查询正好遇到原答案返回时沿用原任务号。

[Compare v1.2.3 → v1.3.0](https://github.com/Uderwood-TZ/gemini-desktop-bridge/compare/v1.2.3...v1.3.0)

## v1.2.3 — Start safely after a detached job

- Allow a new request when an untracked Gemini view still shows generation in progress.
- Verify a fresh conversation, an empty input and the selected mode before sending. Preserve drafts and leave confirmation dialogs untouched.

**中文**　旧任务已解除跟踪、界面仍显示忙碌时，可以另开新会话。发送前核实输入框为空、旧提问已消失且模式正确，保留草稿和确认弹窗。

[Compare v1.2.2 → v1.2.3](https://github.com/Uderwood-TZ/gemini-desktop-bridge/compare/v1.2.2...v1.2.3)

## v1.2.2 — Recovery for already-open MCP sessions

- Return a terminal `detached` state with reason `session_changed` directly from the PowerShell worker when the expected question disappears during polling or cancellation.
- This lets an already-running MCP process recognize a released job when it loads the updated worker.

**中文**　轮询或取消时若提问已不匹配，后台脚本直接返回解除跟踪状态。已启动的 MCP 进程也能识别这次恢复。

[Compare v1.2.1 → v1.2.2](https://github.com/Uderwood-TZ/gemini-desktop-bridge/compare/v1.2.1...v1.2.2)

## v1.2.1 — Automatic release after a session change

- Convert `session_changed` to a local `detached` result. A different request can proceed without a tracking-release prompt.
- Avoid immediately resending the same question during recovery. Releasing tracking does not cancel the original Gemini execution.

**中文**　找不到原会话时自动解除本地跟踪，无需再次确认。新问题可以继续提交，恢复期间避免把同一问题再发一次。原请求仍可能在 Gemini 端运行。

[Compare v1.2.0 → v1.2.1](https://github.com/Uderwood-TZ/gemini-desktop-bridge/compare/v1.2.0...v1.2.1)

## v1.2.0 — First public bridge

- Introduce the Windows CLI, Codex marketplace package and local MCP tools for Gemini chat and Task mode.
- Run Gemini and its accessibility worker on a dedicated Windows desktop. Reuse the app-managed sign-in across Codex sessions.
- Track jobs locally, retrieve results, request cancellation or release tracking. Browser authorization and the initial Task disclosure require explicit consent.

**中文**　首个公开版本提供 Windows 命令行、Codex 插件与 MCP 工具，支持普通对话、任务、结果查询、取消和解除跟踪。Gemini 在独立后台桌面运行，各对话共用应用自身的登录状态。

[Source at v1.2.0](https://github.com/Uderwood-TZ/gemini-desktop-bridge/tree/v1.2.0)
