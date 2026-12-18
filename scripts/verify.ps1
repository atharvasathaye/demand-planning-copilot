# Lint + fresh-data reproduction + all tests (incl. Streamlit AppTest) + recorded-AI eval. Writes docs\test-report.md.
# Optional browser smoke: install requirements-dev.txt and run "python -m playwright install chromium",
# start scripts\demo.ps1 in another window, then:  scripts\verify.ps1 -Browser http://localhost:8501
param([string]$Browser = "")
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
if ($Browser) { & .\.venv\Scripts\python.exe scripts\verify.py --browser $Browser }
else { & .\.venv\Scripts\python.exe scripts\verify.py }
exit $LASTEXITCODE
