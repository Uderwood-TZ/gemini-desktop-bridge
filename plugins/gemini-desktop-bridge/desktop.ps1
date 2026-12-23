param([Parameter(Mandatory=$true)][string]$RequestFile, [Parameter(Mandatory=$true)][string]$ResultFile)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
Add-Type -TypeDefinition @'
using System;
using System.Diagnostics;
using System.Text;
using System.Runtime.InteropServices;
public static class GeminiNative {
    private const string IsolatedName = "CodexGeminiIsolated";
    private delegate bool WindowCallback(IntPtr window, IntPtr parameter);
    [DllImport("kernel32.dll")] private static extern uint GetCurrentThreadId();
    [DllImport("user32.dll")] private static extern IntPtr GetThreadDesktop(uint threadId);
    [DllImport("user32.dll")] private static extern IntPtr OpenInputDesktop(uint flags, bool inherit, uint access);
    [DllImport("user32.dll")] private static extern bool CloseDesktop(IntPtr desktop);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] private static extern bool GetUserObjectInformation(IntPtr handle, int index, StringBuilder buffer, uint size, out uint needed);
    [DllImport("user32.dll")] private static extern bool EnumDesktopWindows(IntPtr desktop, WindowCallback callback, IntPtr parameter);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr window, out uint processId);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] private static extern int GetWindowText(IntPtr window, StringBuilder text, int capacity);
    [DllImport("user32.dll")] private static extern bool PostMessage(IntPtr window, uint message, IntPtr wParam, IntPtr lParam);
    private static string DesktopName(IntPtr handle) {
        var buffer = new StringBuilder(512); uint needed;
        if (handle == IntPtr.Zero || !GetUserObjectInformation(handle, 2, buffer, (uint)(buffer.Capacity * 2), out needed))
            throw new InvalidOperationException("Cannot verify the Windows desktop identity.");
        return buffer.ToString();
    }
    public static string ActiveInputDesktop() {
        var input = OpenInputDesktop(0, false, 1);
        try { return DesktopName(input); }
        finally { if (input != IntPtr.Zero) CloseDesktop(input); }
    }
    public static void AssertIsolated() {
        if (DesktopName(GetThreadDesktop(GetCurrentThreadId())) != IsolatedName || ActiveInputDesktop() == IsolatedName)
            throw new InvalidOperationException("Refusing to access Gemini from a non-isolated or visible desktop.");
    }
    public static IntPtr FindGeminiWindow() {
        AssertIsolated();
        IntPtr result = IntPtr.Zero;
        EnumDesktopWindows(GetThreadDesktop(GetCurrentThreadId()), (window, unused) => {
            uint pid; GetWindowThreadProcessId(window, out pid);
            var title = new StringBuilder(256); GetWindowText(window, title, title.Capacity);
            if (title.ToString() != "Gemini") return true;
            try {
                using (var process = Process.GetProcessById((int)pid)) {
                    if (process.ProcessName == "Gemini") { result = window; return false; }
                }
            } catch (ArgumentException) { }
            return true;
        }, IntPtr.Zero);
        return result;
    }
    public static void CloseGeminiWindow(IntPtr window) {
        if (FindGeminiWindow() != window || window == IntPtr.Zero) throw new InvalidOperationException("The isolated Gemini window changed.");
        if (!PostMessage(window, 0x0010, IntPtr.Zero, IntPtr.Zero)) throw new InvalidOperationException("Gemini did not accept its window close request.");
    }
}
'@

$scope = [System.Windows.Automation.TreeScope]::Descendants
$types = [System.Windows.Automation.ControlType]
$condition = [System.Windows.Automation.Condition]::TrueCondition
$script:window = [IntPtr]::Zero
$script:sendAttempted = $false
$inputNames = @('为 Gemini 输入提示', 'Enter a prompt for Gemini', 'Enter prompt for Gemini', 'Ask Gemini')
$blankValues = @('', '问问 Gemini', '描述任务', '接着提问', 'Ask Gemini', 'Describe your task', 'Describe task', 'Ask a follow-up', 'Follow up')
$newNames = @('发起新对话', 'New chat', 'Gemini – 发起新对话', 'Gemini – New chat')

function Get-Root {
    [GeminiNative]::AssertIsolated()
    if ([GeminiNative]::FindGeminiWindow() -ne $script:window) { throw 'The isolated Gemini window changed or closed.' }
    return [System.Windows.Automation.AutomationElement]::FromHandle($script:window)
}

function Get-Nodes {
    $root = Get-Root
    return $root.FindAll($scope, $condition)
}

function Read-BridgeRequest([string]$json) {
    # ConvertFrom-Json can silently convert timestamp-shaped prompts to local dates.
    $document = [System.Text.Json.JsonDocument]::Parse($json)
    try {
        $request = @{}
        foreach ($field in $document.RootElement.EnumerateObject()) {
            $request[$field.Name] = switch ($field.Value.ValueKind.ToString()) {
                'String' { $field.Value.GetString() }
                'True' { $true }
                'False' { $false }
                'Null' { $null }
                default { throw 'Unexpected bridge request field type.' }
            }
        }
        return $request
    } finally {
        $document.Dispose()
    }
}

function Test-MessageElement($nodes, [int]$index) {
    # UIA lists descendants contiguously. Check only candidate status labels.
    for ($i = $index; $i -ge 0; $i--) {
        $item = $nodes[$i].Current
        if ($item.AutomationId -like 'model-response-message-content*' -or
            $item.ClassName -match '\b(user-query-bubble-with-background|query-content|screen-reader-user-query-label)\b') {
            if ($i -eq $index -or $index -le $i + $nodes[$i].FindAll($scope, $condition).Count) { return $true }
            if ($item.AutomationId -like 'model-response-message-content*') { break }
        }
    }
    return $false
}

function Find-Named($nodes, [string[]]$names, $controlType = $null, [switch]$OutsideMessages) {
    # Read each accessible name once, preserving the requested order of controls.
    $matchesByName = @{}
    for ($i = 0; $i -lt $nodes.Count; $i++) {
        $node = $nodes[$i]
        try {
            $item = $node.Current
            $name = $item.Name
            if ($name -notin $names -or ($controlType -and $item.ControlType -ne $controlType)) { continue }
            if ($OutsideMessages -and (Test-MessageElement $nodes $i)) { continue }
            if ($name -eq $names[0]) { return $node }
            if (!$matchesByName.ContainsKey($name)) { $matchesByName[$name] = $node }
        } catch [System.Windows.Automation.ElementNotAvailableException] {}
    }
    foreach ($name in $names) {
        if ($matchesByName.ContainsKey($name)) { return $matchesByName[$name] }
    }
    return $null
}

function Find-Composer($nodes) {
    $edit = Find-Named $nodes $inputNames $types::Edit
    if ($edit) { return $edit }
    foreach ($node in $nodes) {
        if ($node.Current.ControlType -eq $types::Edit -and $node.Current.ClassName -match '\bql-editor\b') {
            return $node
        }
    }
    return $null
}

function Connect-Desktop {
    [GeminiNative]::AssertIsolated()
    for ($i = 0; $i -lt 28; $i++) {
        $script:window = [GeminiNative]::FindGeminiWindow()
        if ($script:window -ne [IntPtr]::Zero) { break }
        Start-Sleep -Milliseconds 500
    }
    if ($script:window -eq [IntPtr]::Zero) { throw 'No Gemini window is present on the isolated desktop. The main desktop will not be accessed.' }
    $nodes = @(Get-Nodes)
    if ($nodes.Count -lt 25 -and !(Get-Login $nodes) -and !(Get-LoginPending $nodes)) {
        for ($i = 0; $i -lt 12 -and $nodes.Count -lt 25; $i++) {
            Start-Sleep -Milliseconds 500
            $nodes = @(Get-Nodes)
        }
    }
    if ($nodes.Count -lt 25 -and !(Get-Login $nodes) -and !(Get-LoginPending $nodes)) { throw 'Gemini chat accessibility tree is unavailable on the isolated desktop.' }
    return $nodes
}

function Get-Value($edit) {
    return [string]$edit.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value
}

function Normalize-Text([string]$value) {
    return ($value -replace "`r`n", "`n" -replace "`r", "`n").Trim()
}

function Is-Blank($edit) {
    return ($edit.Current.ClassName -match '\bql-blank\b' -or (Get-Value $edit).Trim() -in $blankValues)
}

function Invoke-Control($control) {
    if (!$control -or !$control.Current.IsEnabled) { throw 'Gemini action control is unavailable.' }
    [GeminiNative]::AssertIsolated()
    $control.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
}

function Get-Confirmation($nodes) {
    $onboarding = Find-Named $nodes @('Spark onboarding', '将任务交给 Gemini', 'Delegate tasks to Gemini') -OutsideMessages
    if ($onboarding) { return $onboarding }
    return Find-Named $nodes @('允许一次', '始终允许', 'Allow once', 'Always allow', '批准此操作', 'Approve action') $types::Button
}

function Get-Login($nodes) {
    return Find-Named $nodes @('登录', 'Sign in', 'Sign In') $types::Button
}

function Get-LoginPending($nodes) {
    return Find-Named $nodes @('正在登录…', '正在登录...', '请在浏览器中完成登录以继续。', 'Signing in…', 'Signing in...', 'Complete sign-in in your browser to continue.') $types::Text -OutsideMessages
}

function Get-Busy($nodes) {
    $stop = Find-Named $nodes @('停止回答', 'Stop response', 'Stop generating', '停止任务', 'Stop task') $types::Button
    if ($stop) { return $stop }
    return Find-Named $nodes @('Gemini 正在输入', 'Gemini is typing', '任务正在运行', 'Task is running') -OutsideMessages
}

function Get-LatestQuery($nodes) {
    # The accessible label can be a shortened preview. Prefer its enclosing bubble.
    $label = $null
    for ($i = $nodes.Count - 1; $i -ge 0; $i--) {
        $node = $nodes[$i]
        if ($label -and $node.Current.AutomationId -like 'model-response-message-content*') { break }
        $class = $node.Current.ClassName
        if ($class -match '\bscreen-reader-user-query-label\b') {
            if ($label) { break }
            $label = $node
        }
        if ($class -match '\b(user-query-bubble-with-background|query-content)\b') { return $node }
    }
    return $label
}

function Normalize-Query([string]$value) {
    return (($value -replace '[\u200B\uFEFF]', '') -replace '\s+', ' ').Trim()
}

function Query-Matches($nodes, [string]$prompt) {
    $query = Get-LatestQuery $nodes
    if (!$query) { return $false }
    $expected = Normalize-Query $prompt
    if (!$expected) { return $false }
    if ($query.Current.ClassName -match '\bscreen-reader-user-query-label\b') {
        $label = $query.Current.Name
    } else {
        $label = ''
        $parts = foreach ($child in $query.FindAll($scope, $condition)) {
            $item = $child.Current
            if ($item.ClassName -match '\bscreen-reader-user-query-label\b') {
                $label = $item.Name
            } elseif ($item.ControlType -eq $types::Text) {
                $item.Name
            }
        }
        $body = Normalize-Query ($parts -join '')
        if ($body) {
            if ($body.Equals($expected, [StringComparison]::Ordinal)) { return $true }
            # Some builds split paragraphs into text nodes without line separators.
            return (Normalize-Query ($parts -join ' ')).Equals($expected, [StringComparison]::Ordinal)
        }
    }
    $actual = Normalize-Query ($label -replace '^(你说|You said)\s*[:：]?\s*', '')
    return $actual.Equals($expected, [StringComparison]::Ordinal)
}

function Conversation-Url([string]$value) {
    if ($value -match '^https://gemini\.google\.com/(?:u/\d+/)?app/[a-zA-Z0-9_-]+(?:[?#].*)?$') {
        return ($value -replace '[?#].*$', '')
    }
    return ''
}

function Get-Conversation($nodes) {
    foreach ($node in $nodes) {
        if ($node.Current.ControlType -eq $types::Document) {
            try {
                $url = Conversation-Url (Get-Value $node)
                if ($url) { return @{conversation=$url; title=$node.Current.Name} }
            } catch {}
        }
    }
    return @{}
}

function Find-ConversationLink($nodes, [string]$url) {
    foreach ($node in $nodes) {
        if ($node.Current.ControlType -eq $types::Hyperlink) {
            try {
                if ((Conversation-Url (Get-Value $node)) -ceq $url) { return $node }
            } catch {}
        }
    }
    return $null
}

function Open-SavedConversation($nodes, [string]$url) {
    if (!(Conversation-Url $url)) { return $false }
    $link = Find-ConversationLink $nodes $url
    if ($link) {
        Invoke-Control $link
        return $true
    }
    # Gemini removes recent links from the accessibility tree when the sidebar closes.
    $open = Find-Named $nodes @('打开边栏', '打开侧边栏', 'Open sidebar', 'Expand sidebar') $types::Button
    $pattern = $null
    $expand = [System.Windows.Automation.ExpandCollapsePattern]::Pattern
    if (!$open -or !$open.Current.IsEnabled -or !$open.TryGetCurrentPattern($expand, [ref]$pattern)) { return $false }
    [GeminiNative]::AssertIsolated()
    $pattern.Expand()
    try {
        for ($i = 0; $i -lt 8; $i++) {
            Start-Sleep -Milliseconds 300
            $nodes = @(Get-Nodes)
            $link = Find-ConversationLink $nodes $url
            if (!$link) { continue }
            $edit = Find-Composer $nodes
            if (!$edit -or !(Is-Blank $edit) -or (Get-Busy $nodes) -or (Get-Confirmation $nodes)) { return $false }
            Invoke-Control $link
            return $true
        }
        return $false
    } finally {
        $close = Find-Named @(Get-Nodes) @('关闭边栏', '关闭侧边栏', 'Close sidebar', 'Collapse sidebar') $types::Button
        if ($close -and $close.TryGetCurrentPattern($expand, [ref]$pattern)) {
            [GeminiNative]::AssertIsolated()
            $pattern.Collapse()
        }
    }
}

function Get-LatestBodyIndex($nodes) {
    $bodyIndex = -1
    for ($i = $nodes.Count - 1; $i -ge 0; $i--) {
        $item = $nodes[$i].Current
        if ($item.ClassName -match '\b(user-query-bubble-with-background|query-content|screen-reader-user-query-label)\b') {
            return $bodyIndex
        }
        if ($bodyIndex -lt 0 -and $item.AutomationId -like 'model-response-message-content*') {
            $bodyIndex = $i
        }
    }
    return -1
}

function Get-FinalBody($nodes) {
    # Ignore older turns and copy buttons inside the response (e.g. code snippets).
    $bodyIndex = Get-LatestBodyIndex $nodes
    if ($bodyIndex -lt 0) { return $null }
    $body = $nodes[$bodyIndex]
    $after = $bodyIndex + 1 + $body.FindAll($scope, $condition).Count
    if ($after -ge $nodes.Count) { return $null }
    $copy = Find-Named $nodes[$after..($nodes.Count - 1)] @('复制', 'Copy', 'Copy response', '复制回答') $types::Button
    if ($copy -and $copy.Current.IsEnabled) { return $body }
    return $null
}

function Get-Response($nodes) {
    $body = Get-FinalBody $nodes
    if (!$body) { return '' }
    $walker = [System.Windows.Automation.TreeWalker]::RawViewWalker
    $parent = $body
    while ($parent -and $parent.Current.ControlType -ne $types::Document) { $parent = $walker.GetParent($parent) }
    if ($parent) {
        try {
            $textPattern = $parent.GetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern)
            $part = $textPattern.RangeFromChild($body).GetText(-1).Trim()
            if ($part) { return $part }
        } catch {}
    }
    $parts = foreach ($node in $body.FindAll($scope, $condition)) {
        if ($node.Current.ControlType -in @($types::Text, $types::Hyperlink, $types::DataItem) -and $node.Current.Name) {
            $node.Current.Name
        }
    }
    return ($parts -join "`n").Trim()
}

function Get-JobView([string]$prompt, [string]$mode, [string]$conversation) {
    # Navigation briefly removes the query from the accessibility tree.
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $navigationAttempted = $false
    while ($true) {
        $nodes = @(Get-Nodes)
        if (Get-Confirmation $nodes) { return @{status='needs_confirmation'; message='Gemini is awaiting confirmation. Review the request in the Gemini desktop app.'} }
        if ((Get-Login $nodes) -or (Get-LoginPending $nodes)) {
            return @{status='unavailable'; message='Gemini sign-in is unavailable. Tracking is retained.'}
        }
        $identity = Get-Conversation $nodes
        if ((!$conversation -or $identity.conversation -ceq $conversation) -and (Query-Matches $nodes $prompt)) { break }
        if ($timer.Elapsed.TotalSeconds -ge 6) {
            return @{status='detached'; reason='session_changed'; message='The previous Gemini conversation could not be verified after retrying. Local tracking was released. The original request may still execute in Gemini.'}
        }
        if ($conversation -and !$navigationAttempted -and $identity.conversation -cne $conversation -and !(Get-Busy $nodes)) {
            $edit = Find-Composer $nodes
            if ($edit -and (Is-Blank $edit)) {
                $navigationAttempted = $true
                if (Open-SavedConversation $nodes $conversation) { $timer.Restart() }
            }
        }
        Start-Sleep -Milliseconds 400
    }
    if ($mode -eq 'chat' -and !$conversation -and !$identity.conversation -and (Get-LatestBodyIndex $nodes) -lt 0) {
        return @{status='running'; awaiting_conversation=$true; message='Gemini has not yet exposed a conversation address or response body.'}
    }
    if (Get-Busy $nodes) { return (@{status='running'} + $identity) }
    $response = Get-Response $nodes
    if (!$response) { return (@{status='running'; message='Gemini has not exposed a final response for this turn yet.'} + $identity) }
    return (@{status='completed'; answer=$response} + $identity)
}

function Save-SendCheckpoint([string]$jobId, [string]$previous) {
    # Older MCP clients don't pass an ID. Never derive a path from free-form text.
    if (!$jobId) { return }
    if ($jobId -cnotmatch '\Agd-[a-f0-9]{32}\z') { throw 'Invalid submission ID.' }
    $root = [IO.Path]::GetDirectoryName($RequestFile)
    $path = [IO.Path]::Combine($root, "send-$jobId.json")
    $stream = [IO.File]::Open($path, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
    try {
        $bytes = [Text.Encoding]::UTF8.GetBytes((@{previous=$previous} | ConvertTo-Json -Compress))
        $stream.Write($bytes, 0, $bytes.Length)
        $stream.Flush($true)
    } finally { $stream.Dispose() }
}

function Get-ModelId([string]$label) {
    if ($label -match '(?i)\bCarbon\b|碳') { return 'carbon' }
    if ($label -match '(?i)\bNeon\b|氖') { return 'neon' }
    if ($label -match '(?i)\bHelium\b|氦') { return 'helium' }
    if ($label -match '(?i)\bAuto\b|自动') { return 'auto' }
    return $null
}

function Find-ModelSelector($nodes) {
    foreach ($node in $nodes) {
        try {
            $item = $node.Current
            if ($item.ControlType -eq $types::Button -and
                $item.ClassName -match '\binput-area-switch\b' -and
                $item.Name -match '模式选择器|mode selector|model selector') { return $node }
        } catch [System.Windows.Automation.ElementNotAvailableException] {}
    }
    return $null
}

function Read-ModelMenu($nodes) {
    for ($i=0; $i -lt $nodes.Count; $i++) {
        try {
            $node=$nodes[$i]; $item=$node.Current
            if ($item.ControlType -ne $types::RadioButton -or $item.IsOffscreen -or (Test-MessageElement $nodes $i)) { continue }
            $id=Get-ModelId $item.Name
            if ($id) {
                $selected=$node.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Current.IsSelected
                @{id=$id;label=$item.Name;enabled=$item.IsEnabled;selected=$selected;control=$node}
            }
        } catch [System.Windows.Automation.ElementNotAvailableException] {}
    }
}

function Get-ModelOptions([string]$requestedModel) {
    $selector=Find-ModelSelector @(Get-Nodes)
    if (!$selector -or !$selector.Current.IsEnabled) { throw 'The Gemini model selector is unavailable in this view.' }
    $current=Get-ModelId $selector.Current.Name
    $pattern=$selector.GetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern)
    $openedHere=$pattern.Current.ExpandCollapseState -eq [System.Windows.Automation.ExpandCollapseState]::Collapsed
    try {
        [GeminiNative]::AssertIsolated()
        if ($openedHere) { $pattern.Expand() }
        $entries=@()
        for($i=0;$i -lt 12 -and !$entries.Count;$i++){
            Start-Sleep -Milliseconds 150
            $entries=@(Read-ModelMenu @(Get-Nodes))
        }
        if (!$entries.Count) { throw 'No supported Gemini model modes were discovered.' }
        if ($requestedModel) {
            $matches=@($entries|Where-Object { $_.id -eq $requestedModel -and $_.enabled })
            if ($matches.Count -ne 1) { throw "Requested Gemini model mode '$requestedModel' is unavailable. No prompt was sent." }
            if ($current -ne $requestedModel) { Invoke-Control $matches[0].control }
            for($i=0;$i -lt 16;$i++){
                Start-Sleep -Milliseconds 150
                $nodes=@(Get-Nodes)
                $selector=Find-ModelSelector $nodes
                if ($selector -and (Get-ModelId $selector.Current.Name) -eq $requestedModel) {
                    return @{status='ready';selected_model=$requestedModel}
                }
                # A clickable radio can still be subscription-gated. Dismiss
                # only the upgrade prompt opened by this model selection.
                if (!(Find-Composer $nodes)) {
                    $upgrade=Find-Named $nodes @('升级','Upgrade') $types::Button
                    $later=Find-Named $nodes @('以后再说','Maybe later','Not now') $types::Button
                    if ($upgrade -and $later) {
                        Invoke-Control $later
                        throw "Gemini model mode '$requestedModel' requires an account upgrade. No prompt was sent."
                    }
                }
            }
            throw "Gemini did not confirm the requested model mode '$requestedModel'. No prompt was sent."
        }
        return @{status='ready';selected_model=$current;models=@($entries|ForEach-Object{
            @{id=$_.id;label=$_.label;enabled=$_.enabled;selected=$_.selected}
        })}
    } finally {
        if ($openedHere) {
            try {
                [GeminiNative]::AssertIsolated()
                $fresh=Find-ModelSelector @(Get-Nodes)
                if ($fresh) {
                    $menu=$fresh.GetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern)
                    if ($menu.Current.ExpandCollapseState -eq [System.Windows.Automation.ExpandCollapseState]::Expanded) { $menu.Collapse() }
                }
            } catch [System.Windows.Automation.ElementNotAvailableException] {}
        }
    }
}

function Submit-Prompt([string]$prompt, [string]$mode, [string]$requestedModel) {
    $nodes = @(Get-Nodes)
    if (Get-Login $nodes) { throw 'The isolated Gemini installation requires Google account sign-in.' }
    if (Get-LoginPending $nodes) { throw 'The isolated Gemini installation is waiting for its Google authorization callback.' }
    if (Get-Confirmation $nodes) { throw 'Gemini is awaiting a task onboarding confirmation.' }
    # The server has already checked its tracked jobs under the desktop lock.
    # A previously detached conversation may still be generating on this view.
    $existing = Find-Composer $nodes
    for ($i = 0; $i -lt 8 -and $existing -and !(Is-Blank $existing); $i++) {
        Start-Sleep -Milliseconds 250
        $nodes = @(Get-Nodes)
        $existing = Find-Composer $nodes
    }
    if ($existing -and !(Is-Blank $existing)) { throw 'Gemini has an unsent draft. Complete or clear it before submitting another prompt.' }
    $newChat = Find-Named $nodes $newNames $types::Hyperlink
    if (!$newChat) { throw 'New chat control not found. Open the main Gemini window.' }
    $previousUrl = (Get-Conversation $nodes).conversation
    Invoke-Control $newChat
    $buttonNames = if ($mode -eq 'task') { @('任务', 'Tasks', 'Task') } else { @('对话', 'Chat') }
    $toggleButton = $null
    for ($i = 0; $i -lt 24; $i++) {
        Start-Sleep -Milliseconds 250
        $nodes = @(Get-Nodes)
        if (Get-Confirmation $nodes) { throw 'Gemini is awaiting confirmation.' }
        $toggleButton = Find-Named $nodes $buttonNames $types::Button
        $edit = Find-Composer $nodes
        $oldQuery = Get-LatestQuery $nodes
        if ($toggleButton -and $edit -and (Is-Blank $edit) -and !$oldQuery) { break }
        $toggleButton = $null
    }
    if (!$toggleButton) { throw "A fresh Gemini $mode conversation could not be verified. No prompt was sent." }
    # Fresh views may expose the mode control before its toggle is usable.
    # Re-read its state after each attempt. Never toggle an already-selected mode.
    $modeVerified=$false
    for($i=0;$i -lt 4;$i++){
        $nodes=@(Get-Nodes)
        if (Get-Confirmation $nodes) { throw 'Gemini is awaiting confirmation.' }
        $toggleButton=Find-Named $nodes $buttonNames $types::Button
        if ($toggleButton -and $toggleButton.Current.IsEnabled) {
            try {
                $toggle=$toggleButton.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern)
                if ($toggle.Current.ToggleState -eq [System.Windows.Automation.ToggleState]::On) {
                    $modeVerified=$true
                    break
                }
                [GeminiNative]::AssertIsolated()
                $toggle.Toggle()
            } catch [System.Management.Automation.MethodInvocationException] {
                # A Chromium/UIA control can temporarily reject Toggle().
                # The next iteration inspects the actual state before retrying.
            }
        }
        Start-Sleep -Milliseconds 500
    }
    if (!$modeVerified) {
        $nodes=@(Get-Nodes)
        $toggleButton=Find-Named $nodes $buttonNames $types::Button
        if (!$toggleButton -or $toggleButton.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern).Current.ToggleState -ne [System.Windows.Automation.ToggleState]::On) {
            throw "Could not switch Gemini to the requested $mode mode. No prompt was sent."
        }
    }
    Start-Sleep -Milliseconds 600
    $nodes = @(Get-Nodes)
    if (Get-Confirmation $nodes) { throw 'Gemini is awaiting confirmation.' }
    if (Get-LatestQuery $nodes) { throw 'The previous Gemini conversation is still selected. No prompt was sent.' }
    $toggleButton = Find-Named $nodes $buttonNames $types::Button
    if (!$toggleButton -or $toggleButton.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern).Current.ToggleState -ne [System.Windows.Automation.ToggleState]::On) {
        throw 'Could not verify the selected Gemini mode.'
    }
    $selection=@{}
    if ($requestedModel) {
        $chosen=Get-ModelOptions $requestedModel
        $selection.selected_model=$chosen.selected_model
        $nodes=@(Get-Nodes)
    } else {
        $selector=Find-ModelSelector $nodes
        if ($selector) {
            $selected=Get-ModelId $selector.Current.Name
            if ($selected) { $selection.selected_model=$selected }
        }
    }
    $edit = Find-Composer $nodes
    if (!$edit -or !(Is-Blank $edit)) { throw 'The new Gemini input is missing or contains a draft.' }
    $edit.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).SetValue($prompt)
    $send = $null
    for ($i = 0; $i -lt 16 -and !$send; $i++) {
        Start-Sleep -Milliseconds 250
        $nodes = @(Get-Nodes)
        $edit = Find-Composer $nodes
        if ($edit -and (Normalize-Text (Get-Value $edit)) -ceq (Normalize-Text $prompt)) {
            $candidate = Find-Named $nodes @('发送', 'Send', 'Send message') $types::Button
            if ($candidate -and $candidate.Current.IsEnabled) { $send = $candidate }
        }
    }
    if (!$send) { throw 'The exact prompt could not be verified in Gemini. A draft may remain visible; no send was attempted.' }
    if ((Get-Confirmation $nodes) -or (Get-LatestQuery $nodes)) {
        throw 'Gemini changed views while preparing the message. No send was attempted.'
    }
    if ($requestedModel) {
        $selector=Find-ModelSelector $nodes
        if (!$selector -or (Get-ModelId $selector.Current.Name) -ne $requestedModel) {
            throw 'Gemini model mode changed before sending. No prompt was sent.'
        }
    }
    $priorUrl = (Get-Conversation $nodes).conversation
    if ($priorUrl -and $priorUrl -ceq $previousUrl) {
        throw 'The previous conversation is still active. No send was attempted.'
    }
    Save-SendCheckpoint $request.job_id $previousUrl
    $script:sendAttempted = $true
    Invoke-Control $send
    $acknowledged = $false
    $timer = [Diagnostics.Stopwatch]::StartNew()
    for ($i = 0; $i -lt 16; $i++) {
        Start-Sleep -Milliseconds 250
        $nodes = @(Get-Nodes)
        if (Get-Confirmation $nodes) { return (@{status='needs_confirmation'; message='Complete the Gemini task onboarding dialog to proceed.'} + $selection) }
        if (Query-Matches $nodes $prompt) {
            $acknowledged = $true
            $identity = Get-Conversation $nodes
            if ($identity.conversation -and $identity.conversation -cne $priorUrl -and $identity.conversation -cne $previousUrl) {
                return (@{status='running'} + $identity + $selection)
            }
        }
        if ($acknowledged -and $timer.Elapsed.TotalSeconds -ge 2) { break }
    }
    if ($acknowledged) { return (@{status='running'} + $selection) }
    return (@{status='submission_unknown'; message='Gemini was instructed to send, but the new query was not yet visible. Check this job before retrying.'} + $selection)
}

function Stop-JobView([string]$prompt, [string]$mode, [string]$conversation) {
    if (!$conversation) { return @{status='unavailable'; message='No verified conversation address. Stop was not clicked.'} }
    $view = Get-JobView $prompt $mode $conversation
    if ($view.status -ne 'running') { return $view }
    $nodes = @(Get-Nodes)
    $current = Get-Conversation $nodes
    if (($view.conversation -and $current.conversation -cne $view.conversation) -or !(Query-Matches $nodes $prompt)) {
        return @{status='unavailable'; message='The conversation changed during cancellation. Check the job again.'}
    }
    $stop = Find-Named $nodes @('停止回答', 'Stop response', 'Stop generating', '停止任务', 'Stop task') $types::Button
    if (!$stop) { return (@{status='running'; message='The job has no available Gemini stop control.'} + (Get-Conversation $nodes)) }
    if (!$stop.Current.IsEnabled) { return (@{status='cancellation_pending'; message='Gemini stop is disabled while the request is being handled.'} + (Get-Conversation $nodes)) }
    Invoke-Control $stop
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Milliseconds 250
        $nodes = @(Get-Nodes)
        $identity = Get-Conversation $nodes
        if ($current.conversation -and $identity.conversation -cne $current.conversation) { continue }
        if ((Query-Matches $nodes $prompt) -and !(Get-Busy $nodes) -and !(Get-Confirmation $nodes)) {
            return (@{status='cancelled'; message='The Gemini stop control was invoked and generation is no longer active.'} + $identity)
        }
    }
    return @{status='cancellation_pending'; message='The stop control was invoked. Gemini has not confirmed that it stopped yet.'}
}

function Detach-JobView([string]$prompt) {
    # Older MCP processes still request this action. Never navigate another window.
    return @{status='detached'; message='Local tracking was released. Gemini may still retain or execute the original request.'}
}

function Confirm-TaskOnboarding {
    $root=Get-Root
    $dialog=$root.FindFirst($scope,[System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::NameProperty,'Spark onboarding'))
    if(!$dialog){throw 'The exact Gemini Task onboarding dialog is not present.'}
    $names=@($dialog.FindAll($scope,$condition)|ForEach-Object{$_.Current.Name})
    $chinese=('将任务交给 Gemini' -in $names -and '监督敏感任务' -in $names -and ($names -match 'Gemini 可能会与第三方共享信息'))
    $english=('Delegate tasks to Gemini' -in $names -and ($names -match 'Supervise sensitive tasks|Oversee sensitive tasks') -and ($names -match 'share information with third parties'))
    if(!$chinese -and !$english){throw 'The displayed terms do not match the known Gemini Task onboarding disclosure.'}
    $button=Find-Named @($dialog.FindAll($scope,$condition)) @('继续','Continue') $types::Button
    Invoke-Control $button
    return @{status='running';message='Gemini Task first-use onboarding accepted; polling can continue.'}
}

function Shutdown-Isolated {
    $nodes=@(Get-Nodes)
    $edit=Find-Composer $nodes
    if ((Get-Busy $nodes) -or (Get-Confirmation $nodes) -or ($edit -and !(Is-Blank $edit))) {
        throw 'Gemini is busy, waiting for confirmation, or contains an unsent draft.'
    }
    [GeminiNative]::CloseGeminiWindow($script:window)
    return @{status='shutdown_requested'}
}

try {
    [GeminiNative]::AssertIsolated()
    $request = Read-BridgeRequest ([IO.File]::ReadAllText($RequestFile))
    if ([GeminiNative]::FindGeminiWindow() -eq [IntPtr]::Zero -and !(Get-Process -Name Gemini -ErrorAction SilentlyContinue)) {
        [IO.File]::WriteAllText($ResultFile, (@{status='needs_start';isolated=$true} | ConvertTo-Json -Compress))
        exit 0
    }
    $nodes = @(Connect-Desktop)
    switch ($request.action) {
        'status' {
            $availability = if (Get-Login $nodes) { 'needs_login' } elseif (Get-LoginPending $nodes) { 'authorization_pending' } elseif (Get-Confirmation $nodes) { 'needs_confirmation' } elseif (Find-Composer $nodes) { 'ready' } else { 'not_ready' }
            $result = @{status=$availability; application='Gemini Desktop'; busy=[bool](Get-Busy $nodes); confirmation=[bool](Get-Confirmation $nodes); accessible=$true; isolated=$true; desktop='CodexGeminiIsolated'; inputDesktop=[GeminiNative]::ActiveInputDesktop()}
        }
        'authorize' {
            $login=Get-Login $nodes
            if (!$login) {
                if (Get-LoginPending $nodes) { $result=@{status='authorization_pending';message='The official Google browser authorization is still waiting for its callback.';isolated=$true} }
                else { $result=@{status='not_needed';message='The Gemini sign-in button is not present. Check status.';isolated=$true} }
            } else {
                Invoke-Control $login
                $result=@{status='authorization_started';message='Gemini has started its official Google sign-in. Complete any account or consent prompt in Chrome, then check status.';isolated=$true}
            }
        }
        'list_models' { $result = Get-ModelOptions '' }
        'submit' { $result = Submit-Prompt $request.prompt $request.mode $request.model }
        'poll' { $result = Get-JobView $request.prompt $request.mode $request.conversation }
        'stop' { $result = Stop-JobView $request.prompt $request.mode $request.conversation }
        'detach' { $result = Detach-JobView $request.prompt }
        'confirm_task_onboarding' { $result = Confirm-TaskOnboarding }
        'shutdown' { $result = Shutdown-Isolated }
        default { throw 'Unknown desktop action.' }
    }
    [IO.File]::WriteAllText($ResultFile, ($result | ConvertTo-Json -Compress -Depth 8))
} catch {
    $status = if ($script:sendAttempted) { 'submission_unknown' } else { 'error' }
    [IO.File]::WriteAllText($ResultFile, (@{status=$status;message=$_.Exception.Message} | ConvertTo-Json -Compress -Depth 4))
}
