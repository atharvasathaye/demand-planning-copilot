# Linux/macOS equivalents of the PowerShell scripts.
setup:
	python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
demo:
	.venv/bin/python -m streamlit run app.py --server.port 8501
verify:
	.venv/bin/python scripts/verify.py
