$ErrorActionPreference = 'Stop'

$ServerDirectory = $PSScriptRoot
$ProjectDirectory = Split-Path -Parent $ServerDirectory
$PythonExecutable = Join-Path $ProjectDirectory 'venv\Scripts\python.exe'
$ApiTaskName = 'KurumsalAjanFastAPI'
$WorkerTaskName = 'KurumsalAjanWorker'
$CurrentUser = [Security.Principal.WindowsIdentity]::GetCurrent().Name

if (-not (Test-Path -LiteralPath $PythonExecutable -PathType Leaf)) {
    throw "Project virtual environment was not found: $PythonExecutable"
}

$Action = New-ScheduledTaskAction `
    -Execute $PythonExecutable `
    -Argument '-m uvicorn nora.api.app:app --app-dir src --host 0.0.0.0 --port 7000' `
    -WorkingDirectory $ServerDirectory
$WorkerAction = New-ScheduledTaskAction `
    -Execute $PythonExecutable `
    -Argument '-m nora.worker' `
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
    -TaskName $ApiTaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Principal $Principal `
    -Settings $Settings `
    -Description 'Starts the local agent and its persistent reminder scheduler at user logon.' `
    -Force | Out-Null
Register-ScheduledTask `
    -TaskName $WorkerTaskName `
    -Action $WorkerAction `
    -Trigger $Trigger `
    -Principal $Principal `
    -Settings $Settings `
    -Description 'Starts the persistent background work queue worker at user logon.' `
    -Force | Out-Null

Write-Host "Registered $ApiTaskName and $WorkerTaskName to start at logon for $CurrentUser."
Write-Host 'The scheduled task runs only while this Windows user is logged in.'
