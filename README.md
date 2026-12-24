<div align="center">

<img src="assets/hero.svg" alt="Gemini Desktop Bridge" width="100%" />

[![Release v1.4.4](https://img.shields.io/badge/release-v1.4.4-6056cd?style=flat-square)](https://github.com/Uderwood-TZ/gemini-desktop-bridge/releases/tag/v1.4.4) [![Windows](https://img.shields.io/badge/Windows-local-1672AE?style=flat-square)](#quick-start) [![MCP](https://img.shields.io/badge/MCP-stdio-46556C?style=flat-square)](https://modelcontextprotocol.io/) [![MIT license](https://img.shields.io/badge/license-MIT-4C596A?style=flat-square)](LICENSE)

[Quick start](#quick-start) &nbsp;·&nbsp; [Tools](#mcp-tools) &nbsp;·&nbsp; [Preapproval](#optional-tool-preapproval) &nbsp;·&nbsp; [Validation](#validation) &nbsp;·&nbsp; [Changelog](CHANGELOG.md) &nbsp;·&nbsp; [中文](#中文简介)

</div>

Use **`@Gemini Desktop Bridge`** to ask a question or start a Gemini Task in the official Windows app. A separate desktop hosts Gemini while you keep working in Codex.

> `@Gemini Desktop Bridge` Use Task mode to compare two experiments that measure the same quantity. Return the methods, uncertainties and sources.

Use `chat` for a direct answer. For longer work, keep the ID from `start_task` and check it with `get_job`.

**Also using Codex for code review?** Try [OpenCode](https://github.com/Uderwood-TZ/opencode-bridge) for a local project review or [DeepSeek](https://github.com/Uderwood-TZ/deepseek-web-bridge) for a second opinion in a separate browser. [Browse all 10 Windows plugins](https://uderwood-tz.github.io/codex-bridges/#marketplace) · [中文目录](https://uderwood-tz.github.io/codex-bridges/zh/#marketplace)

<a name="quick-start"></a>

## ⚡ Quick start

If Python 3.10+, PowerShell 7, Gemini for Windows, and Codex are already available, install the plugin with these two commands.

```powershell
codex plugin marketplace add Uderwood-TZ/gemini-desktop-bridge
codex plugin add gemini-desktop-bridge@gemini-desktop-bridge
```

Then open a new Codex conversation and choose **`@Gemini Desktop Bridge`**. See [installation and account setup](#installation-and-account-setup) for the full prerequisites and first-time sign-in.

[Download the release ZIP](https://github.com/Uderwood-TZ/gemini-desktop-bridge/archive/refs/tags/v1.4.4.zip) · [Examples](#use-it-in-codex) · [Fixes by release](CHANGELOG.md#fixes)

## ✨ Why Gemini Desktop Bridge?

Gemini Desktop Bridge gives Codex a second research assistant through the Gemini application you already have on Windows. Ask for an independent proof check, delegate a research question, or hand off a task while continuing to work in Codex.

The bridge uses Windows UI Automation inside an isolated desktop. Gemini can receive prompts, generate responses, and complete tasks without the bridge moving your pointer, typing into your active window, or switching your input desktop. Your existing Gemini account and its app-managed login carry across Codex conversations. No Gemini Developer API key is required.

<a name="what-it-can-do"></a>

## 🚀 What it can do

| Capability | What the bridge actually does |
| --- | --- |
| **Codex integration** | Installs as `@Gemini Desktop Bridge` through a local or GitHub-backed Codex marketplace. |
| **Gemini chat** | Sends a verified prompt in normal chat mode and retrieves the real response from the app. |
| **Model mode selection** | Reads the isolated Gemini model selector and verifies an explicit mode before sending the prompt. |
| **Gemini Tasks** | Selects Task mode, submits a request, and returns a job ID for asynchronous polling. |
| **Desktop isolation** | Creates a dedicated non-input Win32 desktop. Both Gemini and its automation worker run on it. |
| **Shared sign-in** | Reuses the same app-managed sign-in across independent Codex conversations and MCP processes. |
| **Multi-window queue** | Gives distinct requests separate IDs and queues them in order while one window uses Gemini. |
| **Job recovery** | Checks the full prompt, retries while a conversation loads and reopens saved conversations from recent history. |
| **First-use setup** | Starts official Google authorization only on explicit request and gates known Task onboarding on explicit user consent. |

### In action

A real chat and Task-mode result from separate Codex sessions, with identifying job details omitted:

```text
chat       → 5 + 7 等于 12。ISOLATED-CHAT-12
start_task → running
get_job    → 6×7=42
             ISOLATED-TASK-42
```

> [!NOTE]
> The UI worker checks its desktop identity before accessing Gemini. Routine operations refuse to control a Gemini window on the ordinary desktop. The bridge does not call `SwitchDesktop`, simulate mouse or keyboard input, or read the system clipboard.

<a name="installation-and-account-setup"></a>

## 📦 Installation and account setup

### Requirements

- Windows, with the official [Gemini desktop application](https://gemini.google/desktop/) installed and available to your Google account.
- [Codex Desktop or CLI](https://developers.openai.com/codex/) with local plugin and MCP support.
- Python 3.10+ and PowerShell 7. The launcher also supports the Python runtime bundled with Codex when it is available.
- Network access sufficient for the Gemini application itself. Account features and usage limits are determined by Google.

### Install from a local clone

Use the following commands if you prefer to install directly from the source repository:

```powershell
git clone https://github.com/Uderwood-TZ/gemini-desktop-bridge.git
cd gemini-desktop-bridge
codex plugin marketplace add .
codex plugin add gemini-desktop-bridge@gemini-desktop-bridge
```

Start a new Codex conversation and select **`@Gemini Desktop Bridge`**. The project is a community GitHub marketplace package, independent of the official OpenAI Plugin Directory.

### First-time Google sign-in

1. If your normal Gemini app is already signed in, quit it fully before the first bridge call. The bridge deliberately refuses to relocate or close an app on your ordinary desktop.
2. Ask `@Gemini Desktop Bridge` to check its status. It starts Gemini on the dedicated desktop if necessary.
3. If status is `ready`, you are done. If status is `needs_login`, explicitly authorize a one-time Google sign-in using the `authorize` tool. Google may require a browser account-selection or consent step.
4. If the official browser sign-in does not open from the isolated desktop, run `gemini-desktop.cmd shutdown` from the plugin directory to close the idle isolated app. If it remains in the tray, the explicit `shutdown --force` option terminates only the verified idle isolated instance. Complete the first sign-in in normal Gemini, fully quit it, and check the bridge status again. The app's own account data is reused; no credentials need to be copied into the bridge.

For the first Gemini Task, Google may display its Task onboarding disclosure. Review the disclosure about connected applications and possible third-party data sharing. After your explicit consent, the bridge can confirm that known onboarding dialog inside the isolated desktop. Additional task-specific permissions require your decision.

## Optional tool preapproval

To allow Codex to call **all tools in this plugin** without a separate confirmation for each call, add the following table to `~/.codex/config.toml`. If the table already exists, update its setting in place.

```toml
[plugins."gemini-desktop-bridge@gemini-desktop-bridge".mcp_servers."gemini-desktop-bridge"]
default_tools_approval_mode = "approve"
```

Both `chat` and `start_task` use this desktop plugin. Google manages sign-in, and Gemini's initial Task disclosure still requires explicit consent.

Open a new Codex conversation and call `status` to check the installation. To restore inherited approval behavior, remove the setting. Managed approval policies can still apply. [Codex configuration reference](https://learn.chatgpt.com/docs/config-file/config-reference)

## Use it in Codex

**Ask a question**

> `@Gemini Desktop Bridge` Give me an independent derivation of the following result and identify any hidden assumptions.

**Delegate a task**

> `@Gemini Desktop Bridge` Use Task mode to investigate the following question. Return a summary with evidence when the task completes.

**Track a long request**

> `@Gemini Desktop Bridge` Check the job you started earlier and return the result if it has completed.

New Codex conversations use the same local Gemini instance and app-managed login. They do not require fresh Google authorization merely because the Codex conversation changed. Google may independently expire or revoke a login session.

## 🖥️ Command line interface

From the repository root:

```powershell
$gemini = '.\plugins\gemini-desktop-bridge\gemini-desktop.cmd'
& $gemini status
& $gemini chat --prompt 'Explain the result with a worked example.'
& $gemini chat --prompt-file .\question.txt --timeout 45
& $gemini task --prompt 'Prepare a short research summary.'
& $gemini get 'gd-<job-id>'
& $gemini stop 'gd-<job-id>'
& $gemini shutdown
```

The `chat` command uses a 45-second polling budget by default. An individual desktop operation can finish after the budget. Use `--timeout 0` to skip waiting for the answer. Both `chat` and `task` return job IDs, including when a request is still queued.

### 🪟 Working from several windows

Keep each window's job ID. If the bridge returns `queued`, check `queue_position` and poll **that same ID** with `get` or `get_job` every few seconds. A poll can collect a previous job's result and send the next queued prompt. Each caller receives only its own job's result. Matching requests with identical mode and prompt share an ID while outstanding.

| What you see | What happens next |
| --- | --- |
| `queued` | The request is on disk. Polling queued jobs and submitting new work advances the queue. There is no always-on scheduler. |
| `submitting` · `submission_unknown` | Keep polling. Gemini may already have received the prompt. |
| `unavailable` with `state_write_failed` | The local record could not be updated. Keep the job ID, restore write access and poll again. The message may already have been sent. |
| `waiting_for: needs_confirmation` | The earlier request needs a decision in its own window. The bridge leaves it untouched. |
| `failed` with `queue_expired` | The request spent 10 minutes waiting to be sent. The bridge discards its unsent prompt when it next checks the queue. |
| `detached` with `no_conversation` | At least three checks spanning two minutes saw a chat with no address or response body. Tracking ended. The remote request may continue. |

Use `stop` on a queued job to remove it before submission. Updating an existing installation? Start a fresh Codex conversation and check that `status` reports `version` **1.4.4**. Already-running MCP processes can retain older Python code.

After an interrupted send, the same question can still be visible in an earlier conversation. The bridge records the preceding address just before sending and checks new addresses against local job history. Keep polling your own ID while the address is being verified. If Gemini still supplies an unverified result on at least three checks spanning 15 seconds, the bridge releases local tracking without resending. A stop request requires a verified address.

Cancelling an MCP wait or closing the client interrupts local chat polling. Already queued or submitted jobs can still run. Keep the job ID for `get_job` and request `stop_job` explicitly if you want to cancel the job itself. An in-progress desktop operation may take time to return.

For an explicit account sign-in, use `authorize`. For the exact first-use Task disclosure, use `confirm-task-onboarding <job-id>` only after reviewing and accepting Google's terms. `detach <job-id>` releases local tracking if a remote request cannot be stopped; detached requests may continue in Gemini.

### 🧭 Recovering a conversation

Gemini can shorten the screen-reader label for a long prompt. Version 1.3.0 reads the full text from the latest message bubble, including collapsed paragraphs. When a conversation address is available, the bridge also checks it before returning a response.

Keep the job ID and poll with `get` or `get_job`. The worker retries during page transitions. If Gemini has switched views, it can temporarily expand the sidebar on the isolated desktop and follow the saved conversation link. Recovery requires an idle view with a blank composer and a matching link in recent history.

If verification still fails, the bridge releases local tracking automatically and returns `detached` with reason `session_changed`. The original request may continue in Gemini. A new request can proceed in a fresh conversation. Unsent drafts and permission prompts remain protected.

Set `GEMINI_DESKTOP_PYTHON` to an alternate Python executable if required. `GEMINI_DESKTOP_BRIDGE_STATE_DIR` can override the default local state directory.

<a name="mcp-tools"></a>

## 🧰 MCP tools

| Tool | Description |
| --- | --- |
| `status` | Check the bridge version, queue length and active job. Returns `busy` if another worker is accessing Gemini. |
| `chat` | Send a normal conversation prompt and optionally await its answer. |
| `start_task` | Submit a prompt in Gemini Task mode. |
| `list_models` | Read the live visible model modes and their reasoning presets from the isolated desktop. |
| `get_job` | Poll a job and retrieve its actual result, or automatically release local tracking if its conversation cannot be recovered. |
| `stop_job` | Request cancellation of the matching job. |
| `detach_job` | Release local tracking with explicit user intent. |
| `authorize` | Start the official browser sign-in flow with explicit user permission. |
| `confirm_task_onboarding` | Confirm only the known Task first-use disclosure after explicit consent. |

All prompt submission and job polling use Windows accessibility controls. Account sign-in and permissions are managed by Gemini itself. The bridge handles no browser cookies, OAuth tokens, or Google passwords.

### Choose a model mode

Gemini Desktop's model picker exposes combined presets rather than an independent reasoning budget. The bridge supports the actual Auto, Helium, Neon and Carbon picker entries when visible. Their availability depends on the installed app and the account.

| Model mode | Reasoning preset alias |
| --- | --- |
| `auto` | `auto` |
| `helium` | `everyday` / `low` |
| `neon` | `deep` / `high` |
| `carbon` | `complex` / `max` |

The aliases are bridge convenience names for Gemini's combined modes; they do not represent a numeric token budget. Query `list_models` first, then pass `model` or `reasoning_effort` to `chat` or `start_task`. The worker checks the requested mode immediately before sending and returns the confirmed selected model. A visible mode can still require a subscription when selected. The bridge reports that failure and dismisses only the upgrade prompt opened by its selection. It does not upgrade the account or substitute another model. Task-mode selections require the picker to be present in the Task view.

<a name="validation"></a>

## ✅ Validation

The implementation was exercised against the installed Gemini for Windows app (version 1.29.2) and Codex desktop's local app-server. The following were observed in end-to-end tests:

- Gemini remained on a named isolated Windows desktop while the user's input desktop stayed `Default`.
- Codex discovered the MCP tools and retrieved real answers from normal chat and Task mode.
- Separate Codex app-server sessions reused the same signed-in Gemini process and completed multiple tasks without additional Google authorization.
- Foreground window checks stayed unchanged during isolation tests and real chat/task submissions.
- Ordinary calls returned a job ID when Gemini took longer to respond. Cancel and tracking-release flows were exercised on stalled integration requests.
- The distributable marketplace package was separately installed and called through Codex. Automated regression checks cover job lifecycle, isolation safeguards, package metadata and session-change recovery.

The repository includes automated local state and packaging checks. To run them on Windows:

```powershell
python -m unittest discover -s tests -v
```

These checks do not run Google requests or open desktop windows. Gemini desktop UI updates, account availability, and connection quality can affect the live integration. The tested UI is Chinese; the bridge includes common English control selectors, which may require adjustment for other versions or languages.

## 🔐 Scope, privacy, and limitations

- The dedicated Win32 desktop isolates the bridge's window interaction. Gemini still runs as the current Windows user. This arrangement does not provide an independent OS security sandbox for Gemini's own task execution.
- Routine calls leave the user's input desktop alone. An explicitly authorized Google sign-in may open the default browser. The bridge does not initiate new browser sign-ins during normal chat or Task calls.
- Do not ask Gemini to operate on your visible desktop through this bridge. Gemini's connected apps, local and remote execution capabilities, and any third-party data sharing remain governed by Gemini and the permissions you grant it.
- Multiple jobs can wait, with one active Gemini conversation at a time. All clients using the same isolated desktop should share the same state directory. Accessible text can differ from the rendering of attachments and complex mathematics.
- Local job records are stored under `%LOCALAPPDATA%\GeminiDesktopBridge\state` by default. Queued and active prompts and completed answers can be present in those records. They are never included in the repository or sent to a separate bridge service. Gemini receives only the prompts you send to it.
- This is an independent community project. It is not affiliated with Google or OpenAI. Gemini, Google, and Codex are trademarks of their respective owners. Use a supported app installation and respect the applicable account and product terms.

## License

[MIT](LICENSE). Contributions that improve accessibility compatibility, isolation verification, diagnostics, and installation are welcome.

## 中文简介

想让 Codex 再找一个工具复核代码？可以用 [OpenCode](https://github.com/Uderwood-TZ/opencode-bridge) 检查本地项目，也可以只把需要讨论的片段交给 [DeepSeek 网页版](https://github.com/Uderwood-TZ/deepseek-web-bridge)。[在中文目录查看全部 10 个插件](https://uderwood-tz.github.io/codex-bridges/zh/#marketplace)。[看 26 秒安装演示](https://uderwood-tz.github.io/codex-bridges/zh/demo/)。已经装好 Gemini 的用户可以直接沿用。

公开版的工具预授权配置见[可选设置](#optional-tool-preapproval)。使用这个仓库安装的插件时，桌面对话和 Task 共用这一项配置。Google 登录和 Gemini 首次使用 Task 的授权仍由你确认。

Gemini Desktop Bridge 将 Windows 上已安装、已登录的 Gemini 桌面应用接入 Codex。它支持普通对话、任务提交与结果轮询，在独立 Win32 后台桌面运行。日常调用由 Codex 使用 MCP 自动完成，保持用户主桌面的输入窗口不变。首次 Google 登录可能需要一次官方授权；后续新建 Codex 对话共用同一 Gemini 登录状态。详见上方安装步骤与工具说明。

**v1.4.4 支持实时模型模式查询和显式选择。** 可选择 Auto、Helium、Neon、Carbon 等当前客户端可见的模式，发送前会核验实际选中项。部分模式可能需要订阅，桥接会报告此问题。不同问题各有任务号，共用一个 Gemini 窗口按顺序处理。看到 `queued` 后继续用原任务号查询，轮询会推进队列。相同对话模式、相同模型选择和相同内容的在途请求共用任务号。排队超过 10 分钟仍未发出的请求会过期。已打开的旧对话可能仍使用旧进程，可在新对话中调用 `status` 查看版本。

如果返回状态异常或只有“完成”标记却没有答案，请继续查原任务号。关闭 Codex 窗口会结束本次等待，已经排队或提交的任务仍可能继续执行。

从首个公开版本到现在，每版解决的问题都列在[版本对照表](CHANGELOG.md#fixes)里。

长问题会核对完整正文，切换会话后可从近期记录恢复。若仍无法核实，插件会自动解除本地跟踪，原请求仍可能在 Gemini 端运行。详见[逐版更新日志](CHANGELOG.md)和 [GitHub Releases](https://github.com/Uderwood-TZ/gemini-desktop-bridge/releases)。

---

[Back to quick start](#quick-start) &nbsp;·&nbsp; [Release notes](https://github.com/Uderwood-TZ/gemini-desktop-bridge/releases) &nbsp;·&nbsp; [Report an issue](https://github.com/Uderwood-TZ/gemini-desktop-bridge/issues/new)
