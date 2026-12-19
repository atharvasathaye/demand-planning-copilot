"""One-command verification: versions, lint, fresh-data reproduction, pytest, recorded-AI eval, workbook reconcile.
Writes docs/test-report.md with the actual commands and outputs. Exit code != 0 on any failure.
Usage: python scripts/verify.py [--browser URL]   (browser smoke needs a running app + playwright)"""
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
results = []


def run(name, cmd, cwd=ROOT):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env={**__import__("os").environ, "PYTHONPATH": str(ROOT / "src")})
    out = (p.stdout + p.stderr).strip()
    results.append((name, " ".join(str(c) for c in cmd), p.returncode, out))
    print(f"[{'PASS' if p.returncode == 0 else 'FAIL'}] {name}")
    return p.returncode == 0, out


versions = subprocess.run([PY, "-c", "import sys,pandas,numpy,streamlit,plotly,openpyxl,pydantic,pytest;"
                           "print('python',sys.version.split()[0]);"
                           "[print(m.__name__,m.__version__) for m in (pandas,numpy,streamlit,plotly,openpyxl,pydantic,pytest)]"],
                          capture_output=True, text=True).stdout
run("lint (ruff)", [PY, "-m", "ruff", "check", ".", "--exclude", ".venv"])
with tempfile.TemporaryDirectory() as td:
    ok, _ = run("regenerate data with seed 42 into temp dir", [PY, "-m", "dpc.generate", "--out", td])
    diffs = [p.name for p in (ROOT / "data" / "sample").glob("*.csv") if (Path(td) / p.name).read_bytes() != p.read_bytes()]
    results.append(("fresh data byte-identical to data/sample", "compare files", 1 if diffs else 0, f"differences: {diffs or 'none'}"))
    print(f"[{'FAIL' if diffs else 'PASS'}] fresh data byte-identical")
run("pytest (all tests, incl. Streamlit AppTest)", [PY, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rs"])
run("independent re-implementation vs exported workbook", [PY, str(ROOT / "scripts" / "independent_check.py"), str(ROOT / "data" / "sample"), "--export"])
run("recorded-AI evaluation (recorded Claude answers)", [PY, "-m", "dpc.ai_eval", "run", "--source", "claude"])
if "--browser" in sys.argv:
    url = sys.argv[sys.argv.index("--browser") + 1]
    run("browser smoke test (Playwright)", [PY, str(ROOT / "scripts" / "browser_smoke.py"), url] + sys.argv[sys.argv.index("--browser") + 2:])

failed = [r for r in results if r[2] != 0]
lines = ["# Test report", "", f"Generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M UTC} by `python scripts/verify.py`.", "",
         "## Versions", "", "```", versions.strip(), "```", "", "## Results", "",
         "| step | status |", "|---|---|"] + [f"| {n} | {'PASS' if rc == 0 else 'FAIL'} |" for n, _, rc, _ in results]
lines += ["", f"Overall: {'PASS' if not failed else 'FAIL'} ({len(results) - len(failed)}/{len(results)} steps).", "", "## Command output", ""]
for n, cmd, rc, out in results:
    tail = "\n".join(out.splitlines()[-25:])
    lines += [f"### {n}", "", f"`{cmd.replace(PY, 'python').replace(td, '<temporary-directory>').replace(str(ROOT), '.')}` → exit {rc}", "", "```", tail, "```", ""]
(ROOT / "docs" / "test-report.md").write_text("\n".join(lines), encoding="utf-8")
print("wrote docs/test-report.md")
sys.exit(1 if failed else 0)
