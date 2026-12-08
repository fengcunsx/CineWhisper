$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path $PSScriptRoot -Parent
$runtimeRoot = Join-Path $projectRoot '.runtime'
$manifestPath = Join-Path $runtimeRoot 'services.json'
New-Item -ItemType Directory -Path $runtimeRoot -Force | Out-Null
$envPath = Join-Path $projectRoot '.env.local'
if (Test-Path -LiteralPath $envPath) {
    foreach ($line in Get-Content -LiteralPath $envPath -Encoding UTF8) {
        if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$') {
            $name = $matches[1]; $value = $matches[2].Trim()
            if ($value.Length -ge 2 -and (($value.StartsWith('"') -and $value.EndsWith('"')) -or ($value.StartsWith("'") -and $value.EndsWith("'")))) {
                $value = $value.Substring(1, $value.Length - 2)
            }
            if (!(Test-Path "Env:$name")) { [Environment]::SetEnvironmentVariable($name, $value, 'Process') }
        }
    }
}
function Find-LocalExecutable($Configured, $Command, $Fallback) {
    if ($Configured) {
        if (!(Test-Path -LiteralPath $Configured)) { throw "Executable not found: $Configured" }
        return (Resolve-Path -LiteralPath $Configured).Path
    }
    if ($Fallback -and (Test-Path -LiteralPath $Fallback)) { return $Fallback }
    $found = Get-Command $Command -ErrorAction SilentlyContinue
    if ($found) { return $found.Source }
    throw "Missing $Command. Install it or configure its executable in .env.local."
}
function Test-LocalPort([int]$Port) {
    $client = [System.Net.Sockets.TcpClient]::new()
    try { return $client.ConnectAsync('127.0.0.1', $Port).Wait(1000) -and $client.Connected }
    catch { return $false }
    finally { $client.Dispose() }
}
