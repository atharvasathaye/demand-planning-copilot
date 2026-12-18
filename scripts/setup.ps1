# One-time setup on Windows PowerShell. Creates .venv and installs pinned dependencies.
# Usage (from the project folder):  powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

$py = $null
foreach ($v in @("3.13", "3.12", "3.11")) {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        & py "-$v" -c "import sys" 2>$null
        if ($LASTEXITCODE -eq 0) { $py = @("py", "-$v"); break }
    }
}
if (-not $py) { $py = @("python") }
$exe = $py[0]; $pyArgs = @(); if ($py.Length -gt 1) { $pyArgs = $py[1..($py.Length - 1)] }
& $exe @pyArgs -c "import sys; assert sys.version_info >= (3, 11), 'Python 3.11+ required, found ' + sys.version; print('Using Python', sys.version.split()[0])"
if ($LASTEXITCODE -ne 0) { throw "Python 3.11 or newer is required." }

if (-not (Test-Path ".venv")) { & $exe @pyArgs -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
Write-Host "Setup complete. Next: powershell -ExecutionPolicy Bypass -File scripts\demo.ps1"
