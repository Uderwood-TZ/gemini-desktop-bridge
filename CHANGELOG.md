# Release notes · 版本更新

Each entry describes the behavior shipped in its Git tag. See [GitHub Releases](https://github.com/Uderwood-TZ/gemini-desktop-bridge/releases) for downloads.

### Documentation · 2026-12-25

- Linked the shared Codex Bridges marketplace from both README languages. Added two paths for a second review with OpenCode or DeepSeek. Existing Gemini installations and the v1.4.4 runtime are unchanged.
- Added a project banner, direct links to setup and tools, and a worked Codex prompt. The Chinese overview covers the default workflow.
- Linked the public marketplace ID to an optional Codex preapproval example. Clarified how to track Tasks and kept Google sign-in and first-use consent separate from local tool approval.
- Added an opt-in TOML example for the MCP server bundled with this GitHub marketplace. Users can enable it per plugin and restore inherited behavior by removing the setting.

<a name="fixes"></a>

### 按问题查版本 · Fixes by release

| 版本 | 当时的问题或需求 | 这一版做了什么 |
| --- | --- | --- |
| [v1.4.4](https://github.com/Uderwood-TZ/gemini-desktop-bridge/releases/tag/v1.4.4) | Codex 无法选择 Gemini 的模型模式及推理预设；不同模型的同文请求可能被错误去重。 | 实时读取模式菜单、发送前核验选择、识别订阅提示，并将模型选择纳入队列去重。 |
| [v1.4.3](https://github.com/Uderwood-TZ/gemini-desktop-bridge/releases/tag/v1.4.3) | 重复提问时如果发送中断，旧答案可能被当成新答案，停止操作也可能指向旧会话。 | 记录发送前的会话，排除旧地址，停止前先确认目标。 |
| [v1.4.2](https://github.com/Uderwood-TZ/gemini-desktop-bridge/releases/tag/v1.4.2) | 后台异常回包可能导致重复发送或空答案，断开客户端后仍在轮询。 | 核验状态、答案和会话，保留原任务号，停止已断开客户端的等待。 |
| [v1.4.1](https://github.com/Uderwood-TZ/gemini-desktop-bridge/releases/tag/v1.4.1) | 历史记录过多时新请求拿不到锁，重复等待会占满工作线程，正文里的状态词还可能让轮询停不下来。 | 跳过未变化的已完成记录，重复等待直接返回任务号，区分消息正文和界面提示。 |
| [v1.4.0](https://github.com/Uderwood-TZ/gemini-desktop-bridge/releases/tag/v1.4.0) | 多个 Codex 窗口抢用一个 Gemini 窗口，后来的请求长时间等待或直接失败。 | 引入跨窗口队列和独立任务号，空白对话超过阈值后自动释放跟踪。 |
| [v1.3.0](https://github.com/Uderwood-TZ/gemini-desktop-bridge/releases/tag/v1.3.0) | 长问题被截断后误报会话已切换，短暂加载也可能让结果丢失。 | 核实完整正文，等待加载，按保存的地址找回近期会话。 |
| [v1.2.3](https://github.com/Uderwood-TZ/gemini-desktop-bridge/releases/tag/v1.2.3) | 旧任务已解除跟踪，Gemini 仍显示忙碌，新问题无法发出。 | 验证空白新会话、草稿和模式后再发送。 |
| [v1.2.2](https://github.com/Uderwood-TZ/gemini-desktop-bridge/releases/tag/v1.2.2) | 已经打开的 Codex 对话仍在运行旧版服务，无法识别自动恢复。 | 由每次调用都会加载的后台脚本直接返回解除跟踪状态。 |
| [v1.2.1](https://github.com/Uderwood-TZ/gemini-desktop-bridge/releases/tag/v1.2.1) | 原会话丢失后，下一次提问仍被旧任务拦住，反复要求确认。 | 自动解除失配跟踪，避免立即重复发送原问题。 |
| [v1.2.0](https://github.com/Uderwood-TZ/gemini-desktop-bridge/releases/tag/v1.2.0) | Codex 缺少在独立桌面调用已登录 Gemini 应用的入口。 | 首次提供 CLI 和 MCP，支持对话、任务、查询、停止与登录复用。 |

Multiple windows share one Gemini view. Polling advances the queue. Releasing tracking does not guarantee remote cancellation.

## v1.4.4 — Live model modes and verified reasoning presets

**解决的问题**：Codex 以前只能选择普通对话或 Task，无法指定 Gemini 客户端实际的模型模式；选项即使可点击，也可能需要账号升级。

**触发场景**：用户指定 Helium、Neon、Carbon 等模式，或者希望使用更深入的分析模式；多个对话提交相同问题但选择不同模型。

**处理方式**

- 新增 `list_models`，读取隔离桌面中实际可见的模型模式、选中状态和推理预设。
- 普通对话和 Task 的提交接口支持 `model` 与 `reasoning_effort`，选择的是 Gemini 客户端的组合模式。模型选择和别名冲突时明确报错。
- 在发送前选择并核验模式，输入提示后再次核验。实际选中的模式作为任务结果字段返回。
- 识别选择模式后出现的升级提示，只关闭由本次操作打开的订阅提示，保留账号权限。无法使用的选项不会静默替换。
- 同文请求按模型选择区分，避免不同选项错误共用任务号；旧记录仍兼容。
- 新会话的对话/Task 切换控件可能暂时拒绝 UIA Toggle。加入有界重试和当前状态复核；如果仍无法切换，发送前明确失败。

**验证与复现**：通过隔离桌面读取实际模型菜单，使用模拟测试验证队列、模式映射、冲突拒绝和返回值。订阅权限取决于真实客户端。

**适用范围**：当前 Windows Gemini 桌面客户端可见的模型模式。组合推理预设不等同于独立的推理预算。

[查看该版测试](https://github.com/Uderwood-TZ/gemini-desktop-bridge/tree/v1.4.4/tests)

## v1.4.3 — Keep repeated questions tied to their own conversations

**解决的问题**　同一句话问第二次时，若恰好在发送阶段中断，查询可能取回第一次的回答。取消请求在地址未确认时也可能误操作另一个会话。

**触发场景**　第一次提问已在会话 A 完成。第二次发送相同文字时，后台状态停在 `submitting` 或 `submission_unknown`，还没有保存新地址。旧版只核对当前页面最后一个提问及回答完成标志，遇到仍显示 A 的界面时可能错误地报告完成。

**处理方式**　发送前再次检查当前页面并在本地记录前一会话的地址。恢复时，插件检查新地址是否属于前一页面或以前完成的任务。中断后暂时没有地址的答案不会被直接返回。识别到新地址 B 后继续使用原任务号。停止操作先查询并核实地址，无法确认时不会点击停止。

**验证与复现**　用相同提问分别模拟旧地址、无地址、已确认的新地址、地址错配和稍后出现的新地址。v1.4.2 在前两组误收旧答案。新版拦住这两组和地址错配，同时正确接收两组新地址的答案。另测中断后恢复、旧索引升级、停止前核验以及多次失配后的排队恢复。停止操作仅用模拟对象验证。

**写入中断**　模拟发送后任务文件被暂时锁住。旧逻辑可能直接返回写入异常，调用方拿不到原任务号。新版本返回 `state_write_failed` 和已保存的任务号。恢复写入后，第一次查询看到 A 时不采纳旧答案，第二次查询看到 B 时取回新答案，全程只有一次发送。

**实机检查**　46 项离线测试通过。另用本地插件执行四次真实请求。两个 Codex 进程分别通过普通对话和任务模式发送相同文字，两者均返回预期答案，会话地址不同，前台窗口保持不变。随后又在普通对话中重复同一问题，Gemini 持续忙碌且无会话地址和正文，插件未返回旧答案，约两分钟后按 `no_conversation` 规则解除跟踪。再提交一条不同的问题，约 116 秒后通过原任务号取回正确答案。最终排队数为零，临时发送记录已清除。

**两种等待的区别**　已有回答但不能确认归属时，适用下方的 15 秒核验规则。普通对话完全没有地址和正文时，仍按原有的两分钟空白对话规则处理。后者可能放弃一次迟到的真实回复，不能保证 Gemini 的响应速度。

**适用范围**　如果收到的结果持续无法与新会话对应，至少三次核验且首末相隔 15 秒后，插件解除本地跟踪，不自动重发。此规则只限制会话归属不明的结果。正常回答仍可继续生成，原请求仍可能在 Gemini 中运行。旧任务记录缺失时，无法从历史索引判断所有历史地址。

[查看该版测试](https://github.com/Uderwood-TZ/gemini-desktop-bridge/tree/v1.4.3/tests)

### Changes

- Save the previous view before sending. Reject answers that point back to a prior job and wait for a new conversation after an interrupted send.
- Check an unbound request before attempting to stop it. A matching prompt alone cannot authorize a click.
- Return the existing job ID after a failed state update so a client can poll without submitting the question again.
- Add a local address fingerprint to the history index. The temporary send checkpoint stores the previous address and is removed after binding or terminal completion.
- In four live calls, three answers were recovered. One empty chat timed out without an answer. The next request completed using its original job ID.

[Compare v1.4.2 → v1.4.3](https://github.com/Uderwood-TZ/gemini-desktop-bridge/compare/v1.4.2...v1.4.3)

## v1.4.2 — Recovery from invalid replies and disconnected clients

**解决的问题**　后台脚本返回异常状态时，同一个问题可能发两次。只有完成标记而没有答案的回包还可能被当成成功。关闭客户端后，旧进程仍可能继续等到聊天超时。

**触发场景**　旧版会把后台返回的字段直接合并到任务记录中。如果提交时意外收到表示应用就绪的 `ready`，下一次扫描可能跳过这条记录。如果脚本只返回 `completed` 却没有有效答案，原问题会被提前移除。两种情况下重试都可能创建第二个任务。另一个场景是 Codex 取消等待或关闭连接时，正在等待的 MCP 线程仍会继续轮询。

**处理方式**　提交、查询和停止分别校验允许的状态。脚本不能改写任务号、提问、模式和队列字段。完成时必须有非空文本。已有会话地址时，完成或取消回包必须带回同一地址。提交结果不明确时保留原任务号并返回 `submission_unknown`，查询结果暂时无法核实时返回 `unavailable`。收到取消等待通知或连接关闭后，中断本次同步等待。启动 Gemini 前还会再次检查普通桌面，启动后仍找不到应用时明确报告未发送。

**验证与复现**　在离线副本上分别注入 `{"status":"ready"}` 和 `{"status":"completed","pid":4242}`，随后再次提交同一问题。v1.4.1 两组测试都调用两次发送。v1.4.2 每组只发送一次，第二次调用查询原任务。新增测试还覆盖地址错配、无答案、伪造任务字段、启动中出现普通桌面窗口、MCP 取消和输入流关闭。

**实机检查**　37 项离线测试通过。另用两个独立 Codex 进程同时请求普通对话和任务。两个任务号分别取回了预期答案，只生成两条记录。测试结束时队列为空，前台窗口保持不变。

**适用范围**　异常回包由离线测试模拟，无法据此推断它在真实 Gemini 中的出现频率。结束等待不会撤销已排队或提交的工作，也不会强行打断正在进行的桌面操作。判断不清时应保留原任务号，避免重新提问。

[查看该版测试](https://github.com/Uderwood-TZ/gemini-desktop-bridge/tree/v1.4.2/tests)

### Changes

- Validate each worker reply against its action. Ignore unexpected fields and preserve the original job ID when a reply is incomplete.
- Require a nonempty answer and, when known, a matching conversation address before accepting a final response.
- Interrupt the local chat wait when the MCP caller cancels or disconnects. Submitted work stays retrievable.
- Recheck desktop isolation before launching Gemini and report an unsuccessful launch without leaving an unsent job active.

[Compare v1.4.1 → v1.4.2](https://github.com/Uderwood-TZ/gemini-desktop-bridge/compare/v1.4.1...v1.4.2)

## v1.4.1 — Quicker queue checks and accurate status detection

**解决的问题**　历史记录过多时新请求拿不到锁，重复等待会占满工作线程，正文里的状态词还可能让轮询停不下来。

**触发场景**　窗口越多，查询越慢。旧版在排队锁内逐份解析历史回答。相同问题虽然复用了任务号，每个调用仍可能单独等待，耗尽同一 MCP 进程的 6 个工作线程。另一个触发条件是回答恰好写着 `Task is running` 或 `Signing in...`，界面识别会把这些正文当成状态提示。

**处理方式**　为终态记录建立仅含任务号、修改时间和大小的本地索引。记录改变时重新检查，索引损坏时从原文件恢复。每个进程只保留一个同步等待，其余调用可以直接取回任务号。查询和取消先判定排队是否过期。状态识别排除提问和回答正文，读取输入时保留 ISO 时间戳的原始字符串。

**验证与复现**　同一台 Windows 机器上，用 2,200 条模拟历史记录并发排队 20 个请求。旧版 9 个成功，11 个等待锁超时。修复后 20 个全部排队，总计约 0.99 秒。另用 4 个独立进程接手写到一半的索引，确认相同请求只入队一次。真实 Gemini 返回 `Task is running` 后，插件正确给出 `completed`。

**适用范围**　计时覆盖本地排队，不包含模型生成。索引不会清除原有的本地任务文件。旧 MCP 进程可能仍保留旧逻辑，新开 Codex 对话后可用 `status` 核对版本。

[查看该版测试](https://github.com/Uderwood-TZ/gemini-desktop-bridge/tree/v1.4.1/tests)

### Changes

- Reuse a local index of unchanged, completed job files. It records only job IDs, sizes and modification times. Changed records are checked again, and an unreadable index can be rebuilt.
- Let duplicate chat callers reuse the running job ID without occupying all the MCP threads. Check queue expiry before polling another window or cancelling a waiting request.
- Distinguish chat text such as `Task is running` and `Signing in...` from app status indicators. Preserve exact ISO timestamp prompts when reading worker requests.
- Ignore malformed job counters and unexpected job states during discovery. Count only the latest turn's response when checking whether an empty chat has made progress.

**中文**　历史索引不保存问题和答案。重复调用可以直接取得原任务号。排队过期后，查询或取消不会再触发其他窗口的轮询。正文里的状态词不会冒充应用提示，时间戳也会按原文送达。空白对话恢复仍要求多次检查且至少间隔两分钟，任务模式和等待确认的操作不受这条规则影响。

[Compare v1.4.0 → v1.4.1](https://github.com/Uderwood-TZ/gemini-desktop-bridge/compare/v1.4.0...v1.4.1)

## v1.4.0 — Multiple Codex windows, one Gemini queue

**解决的问题**　多个 Codex 窗口抢用一个 Gemini 窗口，后来的请求长时间等待或直接失败。

**触发场景**　一个窗口发起长对话后，另一窗口会等待同一把桌面锁。即便拿到锁，若原任务还在运行，新请求仍可能被拒绝。同一进程等待长对话时，状态查询也可能排在它后面。

**处理方式**　把短暂的排队操作与耗时的桌面操作分开。不同问题按顺序排队，返回各自的任务号和位置。轮询等待中的任务时，插件先收取前一个任务的结果，再发送排到首位的问题。相同模式、相同内容的在途请求沿用一个任务号。已标记为正在发送的记录在进程重启后先查询，避免再次点击发送。

**验证与复现**　对话先发、任务先发两种顺序都做过双窗口实测。两个窗口分别收到对应答案，队列清空。回归测试还覆盖持锁进程退出、取消等待中的请求、旧回答串入新一轮以及代码块内复制按钮引起的提前完成。

**适用范围**　一个 Gemini 窗口同一时刻只处理一个请求。排队由轮询或新请求推进，等待 10 分钟仍未发出的请求会过期。空白对话连续两分钟至少三次未显示地址或正文时可解除跟踪，任务模式和待确认操作不适用。

[查看该版测试](https://github.com/Uderwood-TZ/gemini-desktop-bridge/tree/v1.4.0/tests)

### Changes

- Different prompts can wait in a shared FIFO queue. Each window can check its own position and retrieve its own answer. Identical outstanding requests in the same mode reuse one job ID.
- A busy desktop worker no longer holds up queue admission, cached results or status checks. MCP processes can handle other calls while chat waits.
- Polling a queued job advances the queue. Unsent requests expire after ten minutes. Cancelling a waiting job removes it locally. An interrupted submission is checked before any further action.
- Chat releases tracking if repeated checks find a busy, empty shell with no conversation address or answer for two minutes. It never retries the send automatically. The original request may still run in Gemini. This timeout excludes Tasks and confirmation prompts.
- Responses must follow the latest question and have a completion control outside the body. Malformed history files are preserved and skipped. Detaching no longer navigates Gemini.

**中文**　多窗口可以同时提交，后台按顺序处理。每个窗口凭原任务号查询，重复请求合并，排队超过十分钟仍未发送的请求会过期。普通对话连续两分钟多次检查都只有忙碌标志、没有会话地址或正文时，插件会解除本地跟踪，避免队列一直卡住。原请求可能仍在运行，插件不会自动重发。另修复旧回答串入新问题、代码块复制按钮触发提前完成、历史记录损坏阻塞调用等问题。

[Compare v1.3.0 → v1.4.0](https://github.com/Uderwood-TZ/gemini-desktop-bridge/compare/v1.3.0...v1.4.0)

## v1.3.0 — Full prompts and conversation recovery

**解决的问题**　长问题被截断后误报会话已切换，短暂加载也可能让结果丢失。

**触发场景**　长中文问题、分段文本和折叠消息的屏幕阅读器标签可能只显示开头并带省略号。旧版拿这段预览与完整问题比较，导致界面明明显示正确答案，插件却报告会话已切换。

**处理方式**　优先拼接最后一个提问气泡里的完整文本，兼容段落和空白差异。若有会话地址，再核对地址。页面切换时最多等待约 6 秒，找到已保存的近期会话链接后重新计时。重试恰好遇到答案完成时，返回原任务的答案。

**验证与复现**　可分别提交两个前缀相同、末尾不同的长问题，再切换到其他会话并查询原任务号。该版测试覆盖折叠的多行正文、大小写、末尾差异、加载期间的空页面，以及相同问题在不同会话地址下的错配。

**适用范围**　自动找回依赖已保存的地址和仍可访问的近期会话链接。当前视图须空闲且输入框无草稿。最终无法核实时仍会解除本地跟踪，不能保证找回已删除的记录。

[查看该版测试](https://github.com/Uderwood-TZ/gemini-desktop-bridge/tree/v1.3.0/tests)

### Changes

- Verify the complete latest question, including collapsed paragraphs and multiline text. A truncated screen-reader preview no longer decides whether a conversation matches.
- Retry while Gemini loads. When an idle view has an empty composer, reopen a matching saved address from recent conversations and check the prompt again.
- Reuse the same job when a retry coincides with the original answer becoming available. Add synthetic accessibility tests for long prompts and similar question prefixes.

**中文**　改用完整提问正文核对长问题和多行文本。页面加载时自动重试，必要时从近期记录按地址找回会话。重复查询正好遇到原答案返回时沿用原任务号。

[Compare v1.2.3 → v1.3.0](https://github.com/Uderwood-TZ/gemini-desktop-bridge/compare/v1.2.3...v1.3.0)

## v1.2.3 — Start safely after a detached job

**解决的问题**　旧任务已解除跟踪，Gemini 仍显示忙碌，新问题无法发出。

**触发场景**　本地记录已经结束，Gemini 页面却仍显示旧任务的停止按钮。以往只要界面忙碌就拒绝新请求，导致解除跟踪后还是无法继续使用。

**处理方式**　区分本地仍在跟踪的任务与遗留的忙碌页面。允许从遗留页面发起新会话，等待旧提问消失、输入框清空并确认对话或任务模式已选中。发送前再次检查有无确认弹窗和旧提问。

**验证与复现**　可在隔离环境保留一个已解除本地跟踪、界面仍忙碌的测试会话，然后提交不同问题。只有新会话检查通过才能发送。若输入框含草稿，预期保留草稿并停止提交。这一版改动集中在 PowerShell 提交流程。

**适用范围**　仍在跟踪的任务不会被强行切走。无法确认新会话为空时停止发送。旧任务可能继续在 Gemini 端执行。

[查看该版测试](https://github.com/Uderwood-TZ/gemini-desktop-bridge/tree/v1.2.3/tests)

### Changes

- Allow a new request when an untracked Gemini view still shows generation in progress.
- Verify a fresh conversation, an empty input and the selected mode before sending. Preserve drafts and leave confirmation dialogs untouched.

**中文**　旧任务已解除跟踪、界面仍显示忙碌时，可以另开新会话。发送前核实输入框为空、旧提问已消失且模式正确，保留草稿和确认弹窗。

[Compare v1.2.2 → v1.2.3](https://github.com/Uderwood-TZ/gemini-desktop-bridge/compare/v1.2.2...v1.2.3)

## v1.2.2 — Recovery for already-open MCP sessions

**解决的问题**　已经打开的 Codex 对话仍在运行旧版服务，无法识别自动恢复。

**触发场景**　更新磁盘上的 Python 代码后，已经启动的 MCP 服务仍可能保留旧逻辑。它收到 `session_changed` 后仍把这条记录视为未结束，于是旧对话继续卡住。

**处理方式**　把关键状态转换也放进每次调用时加载的 PowerShell 脚本。查询或停止时若找不到预期问题，脚本直接返回终态 `detached`，并保留原因 `session_changed`。能够识别终态的旧服务也能继续处理新问题。

**验证与复现**　该版回归测试模拟后台脚本直接返回 `detached`。检查旧任务的原因是否保留，以及下一条不同请求能否正常提交。可对照前一版只在 Python 层处理状态变化的行为。

**适用范围**　只覆盖已经加载新后台脚本的旧进程。它不会替换进程内的全部 Python 代码，也不会替用户取消云端任务。

[查看该版测试](https://github.com/Uderwood-TZ/gemini-desktop-bridge/tree/v1.2.2/tests)

### Changes

- Return a terminal `detached` state with reason `session_changed` directly from the PowerShell worker when the expected question disappears during polling or cancellation.
- This lets an already-running MCP process recognize a released job when it loads the updated worker.

**中文**　轮询或取消时若提问已不匹配，后台脚本直接返回解除跟踪状态。已启动的 MCP 进程也能识别这次恢复。

[Compare v1.2.1 → v1.2.2](https://github.com/Uderwood-TZ/gemini-desktop-bridge/compare/v1.2.1...v1.2.2)

## v1.2.1 — Automatic release after a session change

**解决的问题**　原会话丢失后，下一次提问仍被旧任务拦住，反复要求确认。

**触发场景**　Gemini 切换了会话，本地记录仍保留未结束状态。后续提问遇到这条记录时，会反复要求用户决定是否解除跟踪。

**处理方式**　查询或停止返回 `session_changed` 时，记录改为 `detached` 并保留失配原因。提交新问题前也会检查遗留记录。若正在恢复的请求与本次输入一致，直接返回原任务状态，避免立即重复发送。

**验证与复现**　该版新增的测试分别覆盖轮询失配、旧版遗留记录、相同问题重试，以及仍在运行、等待确认或暂时不可用的任务。前两种情况应允许后续不同问题继续，后两种情况不应触发重复发送。

**适用范围**　自动解除只针对会话失配。真实的执行确认仍由用户决定。解除本地跟踪不代表 Gemini 停止了原任务。

[查看该版测试](https://github.com/Uderwood-TZ/gemini-desktop-bridge/tree/v1.2.1/tests)

### Changes

- Convert `session_changed` to a local `detached` result. A different request can proceed without a tracking-release prompt.
- Avoid immediately resending the same question during recovery. Releasing tracking does not cancel the original Gemini execution.

**中文**　找不到原会话时自动解除本地跟踪，无需再次确认。新问题可以继续提交，恢复期间避免把同一问题再发一次。原请求仍可能在 Gemini 端运行。

[Compare v1.2.0 → v1.2.1](https://github.com/Uderwood-TZ/gemini-desktop-bridge/compare/v1.2.0...v1.2.1)

## v1.2.0 — First public bridge

**最初需求**　Codex 缺少在独立桌面调用已登录 Gemini 应用的入口。

**触发场景**　需要在不同 Codex 对话里复用 Windows 上的 Gemini 登录状态，并且在等待长任务期间继续使用自己的键盘、鼠标和前台窗口。

**处理方式**　首次公开 Windows 命令行、Codex 插件和 MCP 工具。在独立的 Win32 桌面启动应用与无障碍脚本，用普通对话和任务两种模式提交问题，并用任务号查询、请求停止或解除跟踪。

**验证与复现**　首版包含 6 个自动化测试，覆盖插件清单、主桌面拒绝机制、任务记录生命周期、首次任务确认、普通提问不触发登录，以及关闭操作保护主桌面应用。用户也可通过 `status` 检查隔离和登录状态。

**适用范围**　依赖 Windows、Gemini 桌面应用和可用的账号。首次授权或登录失效时仍可能需要用户操作。独立桌面隔离窗口交互，应用仍以当前 Windows 用户身份运行。

[查看该版测试](https://github.com/Uderwood-TZ/gemini-desktop-bridge/tree/v1.2.0/tests)

### Changes

- Introduce the Windows CLI, Codex marketplace package and local MCP tools for Gemini chat and Task mode.
- Run Gemini and its accessibility worker on a dedicated Windows desktop. Reuse the app-managed sign-in across Codex sessions.
- Track jobs locally, retrieve results, request cancellation or release tracking. Browser authorization and the initial Task disclosure require explicit consent.

**中文**　首个公开版本提供 Windows 命令行、Codex 插件与 MCP 工具，支持普通对话、任务、结果查询、取消和解除跟踪。Gemini 在独立后台桌面运行，各对话共用应用自身的登录状态。

[Source at v1.2.0](https://github.com/Uderwood-TZ/gemini-desktop-bridge/tree/v1.2.0)
