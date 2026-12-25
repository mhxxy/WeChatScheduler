# In-memory fixtures. Do not query Win32 windows, UI Automation or a real queue.
$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, WindowsBase,System.Drawing
Add-Type 'public static class WeChatScreen {
    public static uint CaptureFlags=2;
    public static bool Details=true;
    public static bool HasDetail(object image) { return Details; }
    public static bool IsIconic(System.IntPtr h) { return false; }
    public static bool IsWindowVisible(System.IntPtr h) { return false; }
}'
$source=Get-Content -Encoding UTF8 -Raw (Join-Path $PSScriptRoot 'wechat_background.ps1')
$source=$source.Substring($source.IndexOf('function Test-PageMarkers'),$source.IndexOf('function Click-Local')-$source.IndexOf('function Test-PageMarkers'))
if (-not $source.Contains('$ui::FromHandle($handle)')) {throw 'missing test stub'}
$source=$source.Replace('$ui::FromHandle($handle)','$mockRoot').Replace('[System.Windows.Automation.AutomationElement]::FromHandle($handle)','$mockRoot')
if ($source.Contains('::FromHandle(')) {throw 'unmocked handle'}
. ([scriptblock]::Create($source))
function Assert-Background { if ($changed) {throw 'changed'} }
function Test-Rejected([scriptblock]$Block,[string]$Expected) {
    try { & $Block | Out-Null } catch {
        if ($_.Exception.Message -notlike "*$Expected*") {throw}
        return
    }
    throw "expected refusal $Expected"
}
$width=900;$height=680
$handle=[IntPtr]42
function Get-PageFrame { [Drawing.Bitmap]::new(10,10) }
function Read-Zone($X,$Y,$Width,$Height,$Zoom,$Gain,$Bias,$Frame) {
    if ($X -eq 67 -and [WeChatScreen]::CaptureFlags -eq 0 -and $alternate) { return @{Text='搜索'} }
    if ($X -eq 67 -and $Y -eq 18 -and $higher) { return @{Text='搜索'} }
    if ($X -ne 67 -and $label) { return @{Text='发送'} }
}
function Get-CurrentTitle([switch]$AllowGroup) { return @{titleKey='mock';target='模拟好友'} }
if (Test-BackgroundPage) {throw 'blank frame accepted'}
if ((Get-PageFailure) -notlike '*有画面*') { throw 'unmatched layout' }
[WeChatScreen]::Details=$false
if ((Test-BackgroundPage) -or (Get-PageFailure) -notlike '*空白*') { throw 'empty frame' }
[WeChatScreen]::Details=$true
$alternate=$true
if (-not (Test-BackgroundPage) -or [WeChatScreen]::CaptureFlags -ne 0) {throw 'alternate'}
$alternate=$false;$label=$true
if (-not (Test-BackgroundPage)) {throw 'header and send button'}
$label=$false;$higher=$true
if (-not (Test-BackgroundPage)) {throw 'higher search label'}
$mockRoot=[pscustomobject]@{Current=@{ProcessId=123;ClassName='mmui::MainWindow';IsEnabled=$true;NativeWindowHandle=42}}
$windows=@(@{Id=123})
$title=[pscustomobject]@{Current=@{Name='模拟好友'}}
$field=[pscustomobject]@{Current=@{IsEnabled=$true}}
$button=[pscustomobject]@{Current=@{Name='发送';IsEnabled=$false}}
$title | Add-Member -MemberType NoteProperty -Name Cached -Value @{ProcessId=123;AutomationId='new.layout.current_chat_name_label'}
$field | Add-Member -MemberType NoteProperty -Name Cached -Value @{ProcessId=123;AutomationId='changed.chat_input_field'}
Add-Member -InputObject $mockRoot -MemberType ScriptMethod -Name FindAll -Value {
    if (-not $missing) { $script:title; $script:field }
    if ($duplicate) { $script:title }
    @{Cached=@{ProcessId=123;AutomationId='search.not_chat_input_field'}}
    @{Cached=@{ProcessId=321;AutomationId='chat_input_field'}}
}
$value=[pscustomobject]@{Current=@{Value='';IsReadOnly=$false}}
$action=[pscustomobject]@{submitted=0}
foreach($item in @($title,$field,$button)){
    Add-Member -InputObject $item -MemberType ScriptMethod -Name GetRuntimeId -Value { @(42,43) }
}
Add-Member -InputObject $field -MemberType ScriptMethod -Name TryGetCurrentPattern -Value {
    param($pattern,[ref]$out)
    $out.Value=$script:value
    return $true
}
Add-Member -InputObject $button -MemberType ScriptMethod -Name TryGetCurrentPattern -Value {
    param($pattern,[ref]$out)
    $out.Value=$script:action
    return $true
}
Add-Member -InputObject $value -MemberType ScriptMethod -Name SetValue -Value {
    param($text)
    $this.Current.Value=$text
    $script:button.Current.IsEnabled=$true
    if ($switchChat) { $script:title.Current.Name='模拟同名二' }
}
Add-Member -InputObject $action -MemberType ScriptMethod -Name Invoke -Value {
    $this.submitted++
    if ($uncertain) { throw '模拟结果不明' }
    $script:value.Current.Value=''
    $script:button.Current.IsEnabled=$false
}
function Find-ChatControls($Root,$Property,$Value) {
    return $button
}
function Get-QuietChat([string]$Target) {
    # Use the same isolated read fixtures, never load a system UIA client.
    $request.mode='check'
    try { $chat=Get-ChatControls $Target }
    finally { $request.mode='send' }
    $mock=[pscustomobject]@{}
    Add-Member -InputObject $mock -MemberType ScriptMethod -Name SetValue -Value {
        param($text)
        $script:value.SetValue($text)
    }
    Add-Member -InputObject $mock -MemberType ScriptMethod -Name Invoke -Value { $script:action.Invoke() }
    return [pscustomobject]@{name=$chat.name;identity=$chat.identity;actions=$mock;
        draft=$value.Current.Value;enabled=$button.Current.IsEnabled}
}
$request=@{target='模拟好友';background=$true;mode='lookup';allowControls=$true;message='模拟正文'}
$first=Get-ChatControls $request.target
if (-not (Invoke-ControlRoute $first | ConvertFrom-Json).controls) {throw 'preview'}
$field.Cached.AutomationId='custom'
$field.Cached.ClassName='mmui::ChatInputField'
$field.Cached.ControlType=[System.Windows.Automation.ControlType]::Edit
if ((Get-ChatControls $request.target).name -cne $request.target) {throw 'chat editor by class'}
$field.Cached.ControlType=[System.Windows.Automation.ControlType]::Text
Test-Rejected {Get-ChatControls $request.target} '输入框 0 个'
$field.Cached.AutomationId='changed.chat_input_field'
$field.Cached.ClassName=''
$mockRoot.Current.NativeWindowHandle=41
Test-Rejected {Get-ChatControls $request.target} '所属'
$mockRoot.Current.NativeWindowHandle=42
$mockRoot.Current.ClassName='Qt51514QWindowIcon'
$request.target='模拟'
$preview=Get-ChatControls $request.target -Preview
if ((Invoke-ControlRoute $preview | ConvertFrom-Json).target -cne '模拟好友') {throw 'Qt preview'}
$request.mode='current'
$request.target=''
$preview=Get-ChatControls ''
if ((Invoke-ControlRoute $preview | ConvertFrom-Json).target -cne '模拟好友' -or $action.submitted) {throw 'Qt current'}
$request.titleKey='must not downgrade'
Test-Rejected {Invoke-ControlRoute $preview} '核对聊天画面'
$request.Remove('titleKey')
$request.target='模拟'
$request.mode='send'
Test-Rejected {Get-ChatControls $request.target -Preview} '完整标题'
$request.target='模拟好友'
$mockRoot.Current.IsEnabled=$false
Test-Rejected {Get-ChatControls $request.target} '不可操作'
$mockRoot.Current.IsEnabled=$true
$request.mode='check'
if ((Invoke-ControlRoute $first) -notlike '*核对*') {throw 'check'}
$request.mode='send'
foreach($guard in @('titleKey','mention','autoKind')) {
    $request[$guard]='mock'
    Test-Rejected {Invoke-ControlRoute $first} '核对聊天画面'
    $request.Remove($guard)
}
Test-Rejected {Get-ChatControls '模拟'} '完整标题'
$duplicate=$true
Test-Rejected {Get-ChatControls $request.target} '唯一核对'
$duplicate=$false
$missing=$true
Test-Rejected {Get-ChatControls $request.target} '标题 0 个、输入框 0 个'
$report=Get-PassiveReport $false
if ($report -notlike '*输入框 0 个*托盘会话*' -or $report.Contains('盖住') -or
        $report.Contains($title.Current.Name) -or $report.Contains($request.message)) {throw 'report'}
$missing=$false
if ((Get-PassiveReport $true) -notlike '*能识别聊天页*标题 1 个*') {throw 'readable'}
$field.Current.IsEnabled=$false
Test-Rejected {Get-ChatControls $request.target} '输入框已禁用'
$field.Current.IsEnabled=$true
$value.Current.Value='现有草稿'
Test-Rejected {Invoke-ControlRoute $first} '已有草稿'
if ($value.Current.Value -cne '现有草稿') { throw 'draft changed' }
$value.Current.Value=''
$switchChat=$true
Test-Rejected {Invoke-ControlRoute $first} '完整标题'
if ($action.submitted) {throw 'unexpected submission'}
$switchChat=$false;$title.Current.Name='模拟好友';$value.Current.Value='';$button.Current.IsEnabled=$false
if ((Invoke-ControlRoute $first) -notlike '*已通过后台控件提交*' -or $action.submitted -ne 1) {throw 'submission'}
$script:sendAttempted=$false;$uncertain=$true
Test-Rejected {Invoke-ControlRoute $first} '模拟结果不明'
if (-not $sendAttempted -or $action.submitted -ne 2) {throw 'must mark for review'}
'PASS alternative frames, exact native preview, duplicate, draft, switched chat, guards, one submission and uncertain outcome'
