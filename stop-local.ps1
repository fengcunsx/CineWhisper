. "$PSScriptRoot\tools\local-common.ps1"
if (!(Test-Path -LiteralPath $manifestPath)) { Write-Host 'No managed services recorded.'; return }
$records = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
foreach ($record in $records) {
    $process = Get-Process -Id $record.Id -ErrorAction SilentlyContinue
    if (!$process) { continue }
    if ($process.Path -eq $record.Executable -and $process.StartTime.ToUniversalTime().Ticks.ToString() -eq $record.StartedTicks) {
        # venv launchers and Next can spawn child processes; stop the owned tree.
        & taskkill.exe /PID $process.Id /T /F | Out-Null
        if ($LASTEXITCODE -ne 0 -and (Get-Process -Id $process.Id -ErrorAction SilentlyContinue)) {
            throw "Failed to stop managed service $($record.Name)."
        }
        Write-Host "Stopped $($record.Name) (PID $($process.Id))"
    } else { Write-Host "Skipped unrelated/reused PID $($record.Id)" }
}
ConvertTo-Json -InputObject @() | Set-Content -LiteralPath $manifestPath -Encoding UTF8
