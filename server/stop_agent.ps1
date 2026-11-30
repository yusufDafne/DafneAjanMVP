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
    if ($task.State -ne 'Running' -and $task.State -ne 'Queued') {
        Write-Host "$taskName is already stopped (state: $($task.State))."
        continue
    }

    Stop-ScheduledTask -TaskName $taskName
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    do {
        $task = Get-ScheduledTask -TaskName $taskName -ErrorAction Stop
        if ($task.State -ne 'Running' -and $task.State -ne 'Queued') {
            break
        }
        Start-Sleep -Seconds 1
    } while ((Get-Date) -lt $deadline)

    if ($task.State -eq 'Running' -or $task.State -eq 'Queued') {
        throw "Could not stop '$taskName' within $TimeoutSeconds seconds. Current state: $($task.State)."
    }

    Write-Host "$taskName stopped."
}
