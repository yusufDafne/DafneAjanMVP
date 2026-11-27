$ErrorActionPreference = 'Stop'

$ServerDirectory = $PSScriptRoot
$ProjectDirectory = Split-Path -Parent $ServerDirectory
$PythonExecutable = Join-Path $ProjectDirectory 'venv\Scripts\python.exe'
$TaskName = 'KurumsalAjanFastAPI'
$CurrentUser = [Security.Principal.WindowsIdentity]::GetCurrent().Name

if (-not (Test-Path -LiteralPath $PythonExecutable -PathType Leaf)) {
    throw "Project virtual environment was not found: $PythonExecutable"
}

$Action = New-ScheduledTaskAction `
    -Execute $PythonExecutable `
    -Argument '-m uvicorn main:app --host 0.0.0.0 --port 8000' `
    -WorkingDirectory $ServerDirectory
$Trigger = New-ScheduledTaskTrigger -AtLogOn -User $CurrentUser
$Principal = New-ScheduledTaskPrincipal `
    -UserId $CurrentUser `
    -LogonType Interactive `
    -RunLevel Limited
$Settings = New-ScheduledTaskSettingsSet `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew `
    -StartWhenAvailable

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Principal $Principal `
    -Settings $Settings `
    -Description 'Starts the local agent and its persistent reminder scheduler at user logon.' `
    -Force | Out-Null

Write-Host "Registered $TaskName to start at logon for $CurrentUser."
Write-Host 'The scheduled task runs only while this Windows user is logged in.'
