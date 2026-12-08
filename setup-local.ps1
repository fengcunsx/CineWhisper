param([string]$PythonExe)
. "$PSScriptRoot\tools\local-common.ps1"
if (!(Test-Path -LiteralPath $envPath)) { Copy-Item -LiteralPath (Join-Path $projectRoot '.env.example') -Destination $envPath }
$configuration = Get-Content -LiteralPath $envPath -Raw -Encoding UTF8
foreach ($key in @('JWT_SECRET','JWT_REFRESH_SECRET')) {
    $bytes = New-Object byte[] 32
    $generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $generator.GetBytes($bytes) } finally { $generator.Dispose() }
    $value = [Convert]::ToBase64String($bytes)
    $configuration = [regex]::Replace($configuration, "(?m)^$key=[ \t]*`r?$", "$key=$value")
}
[IO.File]::WriteAllText($envPath, $configuration, (New-Object Text.UTF8Encoding $false))
if (!$PythonExe) { $PythonExe = $env:PYTHON_EXE }
if (!$PythonExe) { $PythonExe = (Get-Command python.exe -ErrorAction Stop).Source }
& $PythonExe -c 'import sys; assert sys.version_info[:2] == (3,12), "Use Python 3.12 for this project"'
if ($LASTEXITCODE -ne 0) { throw 'Pass -PythonExe with a Python 3.12 executable.' }
$venvPython = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $venvPython)) {
    & $PythonExe -m venv (Join-Path $projectRoot '.venv')
    if ($LASTEXITCODE -ne 0) { throw 'venv creation failed.' }
}
& $venvPython -m pip install -r (Join-Path $projectRoot 'requirements-runtime.lock.txt')
if ($LASTEXITCODE -ne 0) { throw 'Python dependency installation failed.' }
Push-Location (Join-Path $projectRoot 'frontend')
try {
    & npm.cmd ci --legacy-peer-deps
    if ($LASTEXITCODE -ne 0) { throw 'Frontend installation failed.' }
} finally { Pop-Location }
Write-Host 'Dependencies installed. Fill keys in .env.local, restore data, then run start-local.cmd.'
