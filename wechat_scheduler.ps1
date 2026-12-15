$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

$runner = Get-Item -LiteralPath $env:ORCA_WECHAT_RUNNER
$name = 'Orca-WeChat-Agent-test1'
$existing = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
if ($existing -and $existing.Actions.Execute -eq $runner.FullName -and $existing.Actions.Arguments -eq '--run-agent') {
    if ($existing.State -eq 'Disabled') { Enable-ScheduledTask -TaskName $name | Out-Null }
    exit 0
}

$action = New-ScheduledTaskAction -Execute $runner.FullName -Argument '--run-agent' -WorkingDirectory $runner.DirectoryName
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1)
$principal = New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5)
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
