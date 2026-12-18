"""Record verbatim model answers (from a Claude Code session) as replay files, keyed by the exact prompt.

Usage: python scripts/record_replay.py ai/eval/raw/extract_v3_claude_outputs.json --model "<label>" --source claude
The JSON maps note id (ai/eval/notes.jsonl) -> the model's raw text answer, unedited.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from dpc import ai  # noqa: E402
from dpc.ai_eval import DATASETS, load_notes  # noqa: E402
from dpc.ingest import load_dir  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("outputs")
ap.add_argument("--model", required=True)
ap.add_argument("--short", default=None)
ap.add_argument("--source", required=True, choices=["claude", "gemini"])
a = ap.parse_args()
outs = json.loads(Path(a.outputs).read_text(encoding="utf-8"))
bundles = {k: load_dir(v) for k, v in DATASETS.items()}
for n in load_notes():
    if n["id"] in outs:
        p = ai.build_prompt(n["note"], bundles[n.get("dataset", "fixture")])
        print(n["id"], ai.record_reply(p, outs[n["id"]], a.model, a.source, note=n["id"], model_short=a.short).name)
