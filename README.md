<div align="center">

<img src="assets/hero.svg" alt="Gemini Desktop Bridge — Windows isolation and local MCP for Codex" width="100%" />

<h1>Gemini Desktop Bridge</h1>

[![License: MIT](https://img.shields.io/badge/license-MIT-5B80E6?style=flat-square)](LICENSE)
![Windows](https://img.shields.io/badge/Windows-Desktop%20Isolation-0078D4?style=flat-square)
![MCP](https://img.shields.io/badge/MCP-Local%20stdio-7545E8?style=flat-square)
![Release](https://img.shields.io/badge/release-v1.3.0-3AC78E?style=flat-square)
[![GitHub stars](https://img.shields.io/github/stars/Uderwood-TZ/gemini-desktop-bridge?style=flat-square)](https://github.com/Uderwood-TZ/gemini-desktop-bridge/stargazers)

**Delegate conversations and Gemini Tasks from Codex to the official Gemini Windows application, running on a dedicated, invisible Win32 desktop.**

[Quick Start](#quick-start) · [Features](#what-it-can-do) · [Usage](#use-it-in-codex) · [Tools](#mcp-tools) · [Validation](#validation) · [Download ZIP](https://github.com/Uderwood-TZ/gemini-desktop-bridge/archive/refs/tags/v1.3.0.zip) · [中文](#中文简介)

</div>

---

<a name="quick-start"></a>

## ⚡ Quick start

If Python 3.10+, PowerShell 7, Gemini for Windows, and Codex are already available, the marketplace install takes two commands:

```powershell
codex plugin marketplace add Uderwood-TZ/gemini-desktop-bridge
codex plugin add gemini-desktop-bridge@gemini-desktop-bridge
```

Then open a new Codex conversation and choose **`@Gemini Desktop Bridge`**. See [installation and account setup](#installation-and-account-setup) for the full prerequisites and first-time sign-in.

## ✨ Why Gemini Desktop Bridge?

Gemini Desktop Bridge gives Codex a second research assistant through the Gemini application you already have on Windows. Ask for an independent proof check, delegate a research question, or hand off a task while continuing to work in Codex.

The bridge uses Windows UI Automation inside an isolated desktop. Gemini can receive prompts, generate responses, and complete tasks without the bridge moving your pointer, typing into your active window, or switching your input desktop. Your existing Gemini account and its app-managed login carry across Codex conversations. No Gemini Developer API key is required.

<a name="what-it-can-do"></a>

## 🚀 What it can do

| Capability | What the bridge actually does |
| --- | --- |
| **Codex integration** | Installs as `@Gemini Desktop Bridge` through a local or GitHub-backed Codex marketplace. |
| **Gemini chat** | Sends a verified prompt in normal chat mode and retrieves the real response from the app. |
| **Gemini Tasks** | Selects Task mode, submits a request, and returns a job ID for asynchronous polling. |
| **Desktop isolation** | Creates a dedicated non-input Win32 desktop. Both Gemini and its automation worker run on it. |
| **Shared sign-in** | Reuses the same app-managed sign-in across independent Codex conversations and MCP processes. |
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

### Use it in Codex

**Ask a question**

> @Gemini Desktop Bridge Give me an independent derivation of the following result and identify any hidden assumptions.

**Delegate a task**

> @Gemini Desktop Bridge Use Task mode to investigate the following question. Return a summary with evidence when the task completes.

**Track a long request**

> @Gemini Desktop Bridge Check the job you started earlier and return the result if it has completed.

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

The `chat` command waits for a response for up to 45 seconds by default. A longer-running request returns a job ID that can be polled. `task` submits a task and returns a job ID after Gemini acknowledges the submission. Both modes use the actual desktop app and share its session.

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
| `status` | Check the isolated app, login state, and active job. |
| `chat` | Send a normal conversation prompt and optionally await its answer. |
| `start_task` | Submit a prompt in Gemini Task mode. |
| `get_job` | Poll a job and retrieve its actual result, or automatically release local tracking if its conversation cannot be recovered. |
| `stop_job` | Request cancellation of the matching job. |
| `detach_job` | Release local tracking with explicit user intent. |
| `authorize` | Start the official browser sign-in flow with explicit user permission. |
| `confirm_task_onboarding` | Confirm only the known Task first-use disclosure after explicit consent. |

All prompt submission and job polling use Windows accessibility controls. Account sign-in and permissions are managed by Gemini itself. The bridge handles no browser cookies, OAuth tokens, or Google passwords.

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
- One outstanding job is tracked at a time. This prevents multiple Codex requests from overwriting the same desktop conversation. Live results are returned as accessible text; visual formatting, attachments, and complex rendered mathematics may differ from their on-screen representation.
- Local job records are stored under `%LOCALAPPDATA%\GeminiDesktopBridge\state` by default. Active prompts and completed answers can be present in those records. They are never included in the repository or sent to a separate bridge service. Gemini receives only the prompts you send to it.
- This is an independent community project. It is not affiliated with Google or OpenAI. Gemini, Google, and Codex are trademarks of their respective owners. Use a supported app installation and respect the applicable account and product terms.

## License

[MIT](LICENSE). Contributions that improve accessibility compatibility, isolation verification, diagnostics, and installation are welcome.

## 中文简介

Gemini Desktop Bridge 将 Windows 上已安装、已登录的 Gemini 桌面应用接入 Codex。它支持普通对话、任务提交与结果轮询，在独立 Win32 后台桌面运行。日常调用由 Codex 使用 MCP 自动完成，保持用户主桌面的输入窗口不变。首次 Google 登录可能需要一次官方授权；后续新建 Codex 对话共用同一 Gemini 登录状态。详见上方安装步骤与工具说明。

v1.3.0 会读取提问气泡中的完整正文，支持折叠的长问题和多行文本。界面加载时会自动重试。切换会话后，插件可在隔离桌面中展开侧栏，按已保存的会话地址找回近期对话，并核对提问内容。若仍无法核实，插件会自动解除本地跟踪，新问题可直接提交。原请求仍可能在 Gemini 端运行。
