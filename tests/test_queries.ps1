# Exercise the real matching functions against synthetic UI Automation nodes.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$types = [System.Windows.Automation.ControlType]
$path = Join-Path $PSScriptRoot '../plugins/gemini-desktop-bridge/desktop.ps1'
$tokens = $null
$errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($path, [ref]$tokens, [ref]$errors)
if ($errors) { throw $errors[0] }
$functions = @('Get-LatestQuery', 'Normalize-Query', 'Query-Matches', 'Conversation-Url',
               'Find-Named', 'Get-Confirmation', 'Get-Login', 'Get-LoginPending', 'Get-Busy', 'Get-JobView')
foreach ($statement in $ast.EndBlock.Statements) {
    if ($statement -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $statement.Name -in $functions) {
        . ([scriptblock]::Create($statement.Extent.Text))
    }
}

function New-TestNode($type, $class, $name, $children = @()) {
    $node = [pscustomobject]@{ Current = @{ControlType=$type; ClassName=$class; Name=$name}; Children=$children }
    $node | Add-Member -MemberType ScriptMethod -Name FindAll -Value { return $this.Children }
    return $node
}

$prefix = '长文本 sample ' * 18
$prompt = $prefix + "`r`n`r`nCase A + β"
$label = New-TestNode $types::Text 'screen-reader-user-query-label' ('你说 ' + $prefix.Substring(0, 99) + '…')
$bubble = New-TestNode $types::Group 'user-query-bubble-with-background luminous-collapsed' '' @(
    $label
    New-TestNode $types::Text '' $prefix.Trim()
    New-TestNode $types::Text '' 'Case A + β'
    New-TestNode $types::Button '' '展开'
)
$query = @($bubble, $label)
if (!(Query-Matches $query $prompt)) { throw 'Collapsed multiline prompt was lost.' }
if (Query-Matches $query ($prefix + 'Case B + β')) { throw 'Common prefix matched a different suffix.' }
if (Query-Matches $query ($prefix + 'case A + β')) { throw 'Case-sensitive content was ignored.' }
if (Query-Matches @($label) $prompt) { throw 'Incomplete preview was accepted.' }
$short = New-TestNode $types::Text 'screen-reader-user-query-label' 'You said: next'
if (!(Query-Matches @($short) 'next')) { throw 'Short label fallback failed.' }
if (Query-Matches @($bubble, $label, $short) $prompt) { throw 'Earlier turn matched a later reply.' }
if ((Conversation-Url 'https://gemini.google.com/u/1/app/abc_42?x=1') -cne 'https://gemini.google.com/u/1/app/abc_42') {
    throw 'The account-specific conversation URL was lost.'
}
if (Conversation-Url 'https://example.org/app/abc_42') { throw 'Unexpected conversation host.' }

# During navigation the first snapshot can be empty, or show the same text under another ID.
$script:reads = 0
$url = 'https://gemini.google.com/app/test'
function Get-Nodes {
    $script:reads++
    if ($script:reads -gt 1) { return $query }
}
function Get-Conversation($nodes) {
    if ($script:reads -lt 3) { return @{conversation='https://gemini.google.com/app/other'} }
    return @{conversation=$url}
}
function Find-Composer($nodes) { return $null }
function Get-Response($nodes) {
    if ($script:reads -lt 3) { throw 'Read a response from the wrong conversation.' }
    return ''
}
$view = Get-JobView $prompt 'chat' $url
if ($view.status -ne 'running' -or $view.conversation -cne $url -or $script:reads -ne 3) {
    throw 'Navigation retry failed.'
}
