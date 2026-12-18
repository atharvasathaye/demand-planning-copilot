"""Demand Planning Copilot - Streamlit entry point (thin). Synthetic, fictional data only."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from dpc.ui import main  # noqa: E402

main()
