param(
    [switch]$SkipInstall
)

$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Python = Join-Path $Root '.venv\Scripts\python.exe'

Set-Location -LiteralPath $Root
if (-not (Test-Path -LiteralPath $Python)) {
    & python -m venv (Join-Path $Root '.venv')
}
if (-not $SkipInstall) {
    & $Python -m pip install --upgrade pip
    & $Python -m pip install -r requirements-lock.txt
    Push-Location -LiteralPath (Join-Path $Root 'frontend')
    try {
        & npm ci
    }
    finally {
        Pop-Location
    }
}
if (-not (Test-Path -LiteralPath (Join-Path $Root '.env'))) {
    Copy-Item -LiteralPath (Join-Path $Root '.env.example') -Destination (Join-Path $Root '.env')
}

$Backend = $null
$Frontend = $null
try {
    $Backend = Start-Process -FilePath $Python `
        -ArgumentList @('-m', 'uvicorn', 'app.main:app', '--app-dir', 'backend', '--host', '127.0.0.1', '--port', '8000') `
        -WorkingDirectory $Root -PassThru
    $Frontend = Start-Process -FilePath (Get-Command npm.cmd).Source `
        -ArgumentList @('run', 'dev', '--', '--host', '127.0.0.1', '--port', '5173') `
        -WorkingDirectory (Join-Path $Root 'frontend') -PassThru

    Write-Host 'Backend:  http://127.0.0.1:8000/docs'
    Write-Host 'Frontend: http://127.0.0.1:5173'
    Write-Host 'Press Ctrl+C to stop both services.'
    while ($true) {
        Start-Sleep -Seconds 2
        if ($Backend.HasExited) { throw "Backend exited with code $($Backend.ExitCode)." }
        if ($Frontend.HasExited) { throw "Frontend exited with code $($Frontend.ExitCode)." }
    }
}
finally {
    foreach ($Process in @($Backend, $Frontend)) {
        if ($null -ne $Process -and -not $Process.HasExited) {
            Stop-Process -Id $Process.Id
        }
    }
}
