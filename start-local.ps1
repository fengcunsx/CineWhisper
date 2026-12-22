param([switch]$RebuildFrontend)
. "$PSScriptRoot\tools\local-common.ps1"
$pythonExe = Find-LocalExecutable $env:PYTHON_EXE 'python.exe' (Join-Path $projectRoot '.venv\Scripts\python.exe')
$goExe = Find-LocalExecutable $env:GO_EXE 'go.exe' ''
$nodeExe = Find-LocalExecutable $env:NODE_EXE 'node.exe' ''
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONUNBUFFERED = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:DATA_PATH = Join-Path $projectRoot 'go_backend\data'
$env:GRPC_ADDRESS = '127.0.0.1:50051'
$env:NEXT_PUBLIC_API_URL = ''
$env:MOVIE_POSTER_DIR = Join-Path $projectRoot 'frontend\public\posters'
if (!$env:FAISS_INDEX_PATH) { $env:FAISS_INDEX_PATH = Join-Path $projectRoot 'localData\FAISS\vectors' }
if (!$env:FAISS_GTAG_PATH) { $env:FAISS_GTAG_PATH = Join-Path $projectRoot 'localData\FAISS\GTag' }
& $pythonExe -B (Join-Path $projectRoot 'tools\check_local.py')
if ($LASTEXITCODE -ne 0) { throw 'Preflight failed. See doc/local-run.md.' }
if (!(Test-Path -LiteralPath (Join-Path $projectRoot 'frontend\node_modules\next'))) {
    throw 'Frontend dependencies missing. Run setup-local.ps1 first.'
}
if ($RebuildFrontend -or !(Test-Path -LiteralPath (Join-Path $projectRoot 'frontend\.next\BUILD_ID'))) {
    if (Test-LocalPort 3000) { throw 'Stop the frontend before rebuilding it.' }
    Push-Location (Join-Path $projectRoot 'frontend')
    try {
        & (Join-Path (Split-Path $nodeExe) 'npm.cmd') run build
        if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
    } finally { Pop-Location }
}
$records = @()
if (Test-Path -LiteralPath $manifestPath) { $records = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json }
function Start-MovieService($Name, $Executable, $Arguments, $Directory, [int]$Port) {
    if (Test-LocalPort $Port) {
        $owned = @($script:records | Where-Object { $_.Name -eq $Name })
        if ($owned.Count -eq 0) { throw "Port $Port is occupied by an unmanaged service. Stop it before starting $Name." }
        $existing = Get-Process -Id $owned[0].Id -ErrorAction SilentlyContinue
        if (!$existing -or $existing.Path -ne $owned[0].Executable -or $existing.StartTime.ToUniversalTime().Ticks.ToString() -ne $owned[0].StartedTicks) {
            throw "Port $Port is occupied; the recorded $Name process no longer matches."
        }
        Write-Host "$Name already running on $Port."
        return
    }
    $launch = @{
        FilePath=$Executable; WorkingDirectory=$Directory; WindowStyle='Hidden'; PassThru=$true
        RedirectStandardOutput=Join-Path $runtimeRoot "$Name.out.log"
        RedirectStandardError=Join-Path $runtimeRoot "$Name.err.log"
    }
    if ($Arguments.Count -gt 0) { $launch.ArgumentList = $Arguments }
    $process = Start-Process @launch
    $record = [pscustomobject]@{ Name=$Name; Id=$process.Id; Executable=$Executable; StartedTicks=$process.StartTime.ToUniversalTime().Ticks.ToString(); Port=$Port }
    $script:records = @($script:records | Where-Object { $_.Name -ne $Name }) + @($record)
    ConvertTo-Json -InputObject @($script:records) | Set-Content -LiteralPath $manifestPath -Encoding UTF8
    $deadline = [DateTime]::UtcNow.AddSeconds(55)
    while ([DateTime]::UtcNow -lt $deadline) {
        $process.Refresh()
        if ($process.HasExited) { throw "$Name exited. Check .runtime\$Name.err.log." }
        if (Test-LocalPort $Port) { Write-Host "$Name ready on $Port (PID $($process.Id))"; return }
        Start-Sleep -Milliseconds 500
    }
    throw "$Name was not ready in 55 seconds. Check .runtime logs."
}
if (!(Test-LocalPort 9090)) {
    Push-Location (Join-Path $projectRoot 'go_backend')
    try {
        & $goExe build -o (Join-Path $runtimeRoot 'movie-backend.exe') .
        if ($LASTEXITCODE -ne 0) { throw 'Go build failed.' }
    } finally { Pop-Location }
}
try {
    Start-MovieService 'mcp' $pythonExe @('-B','-m','agent.mcpTool.recommendServer') $projectRoot 8000
    Start-MovieService 'agent' $pythonExe @('-B','-m','agent.rpc.server') $projectRoot 50051
    Start-MovieService 'frontend' $nodeExe @('node_modules/next/dist/bin/next','start','--hostname','127.0.0.1') (Join-Path $projectRoot 'frontend') 3000
    Start-MovieService 'backend' (Join-Path $runtimeRoot 'movie-backend.exe') @() (Join-Path $projectRoot 'go_backend') 9090
    # Check the complete Go -> Next.js route before opening the browser.
    $response = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:9090/' -TimeoutSec 15
    if ($response.StatusCode -ne 200) { throw "Homepage returned HTTP $($response.StatusCode)." }
} catch {
    Write-Warning 'Startup incomplete. Logs retained; run stop-local.cmd to stop managed services.'
    throw
}
Write-Host 'CineWhisper ready: http://localhost:9090'
