[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet('all', 'api', 'worker')]
    [string]$Component = 'all',

    [ValidateRange(1, 120)]
    [int]$TimeoutSeconds = 20
)

$ErrorActionPreference = 'Stop'
$taskNames = @{
    api = 'KurumsalAjanFastAPI'
    worker = 'KurumsalAjanWorker'
}
$components = if ($Component -eq 'all') {
    @('api', 'worker')
} else {
    @($Component)
}

foreach ($name in $components) {
    $taskName = $taskNames[$name]
    $task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    if (-not $task) {
        throw "Scheduled task '$taskName' is missing. Run server\install_startup_task.ps1 first."
    }
    if ($task.State -eq 'Disabled') {
        throw "Scheduled task '$taskName' is disabled. Enable it in Task Scheduler first."
    }
    if ($task.State -eq 'Running') {
        Write-Host "$taskName is already running."
        continue
    }

    Start-ScheduledTask -TaskName $taskName
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    do {
        $task = Get-ScheduledTask -TaskName $taskName -ErrorAction Stop
        if ($task.State -eq 'Running') {
            break
        }
        Start-Sleep -Seconds 1
    } while ((Get-Date) -lt $deadline)

    if ($task.State -ne 'Running') {
        $taskInfo = Get-ScheduledTaskInfo -TaskName $taskName
        throw "Could not start '$taskName'. State: $($task.State); last result: $($taskInfo.LastTaskResult). Check Task Scheduler history."
    }

    Write-Host "$taskName is running."
}
