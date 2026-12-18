import subprocess
import sys

from dpc import config as C


def test_independent_reimplementation_matches_workbook():
    r = subprocess.run([sys.executable, str(C.ROOT / "scripts" / "independent_check.py"), str(C.SAMPLE_DIR), "--export"],
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "192/192 values match" in r.stdout
