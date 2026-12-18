# Launch the app locally at http://localhost:8501 (Ctrl+C to stop). Replay AI mode by default.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
if (-not $env:DPC_AI_MODE) { $env:DPC_AI_MODE = "replay" }
& .\.venv\Scripts\python.exe -m streamlit run app.py --server.port 8501 --server.headless false
