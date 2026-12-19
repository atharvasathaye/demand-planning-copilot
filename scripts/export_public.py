"""Build the public repository tree from an allowlist, then scan it for secrets and private content.

Usage: python scripts/export_public.py <target_dir>
Only allow-listed paths are copied (never .git, private/, .streamlit/secrets.toml, outbox/inbox, venvs, caches).
Exit code 1 if the scan finds anything.
"""
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOW = [
    "app.py", "README.md", "LICENSE", "requirements.txt", "requirements-dev.txt", "pyproject.toml", "Makefile",
    ".gitignore", ".gitattributes", ".streamlit/config.toml", ".streamlit/secrets.toml.example", ".github/workflows/ci.yml", ".devcontainer/devcontainer.json",
    "src/dpc", "tests", "data/sample", "data/fixture", "ai/prompts", "ai/replay", "ai/eval", "ai/outbox/.gitkeep",
    "ai/inbox/.gitkeep", "exports/.gitkeep",
    "scripts/verify.py", "scripts/independent_check.py", "scripts/browser_smoke.py", "scripts/record_replay.py",
    "scripts/export_public.py", "scripts/setup.ps1", "scripts/demo.ps1", "scripts/verify.ps1",
    "docs/data-dictionary.md", "docs/decision-log.md", "docs/ai-usage.md", "docs/limitations.md", "docs/maintenance.md",
    "docs/validation-report.md", "docs/test-report.md", "docs/methodology.md", "docs/screenshots",
]
SKIP_PARTS = {"__pycache__", ".pytest_cache", ".ruff_cache"}
PATTERNS = {
    "google api key": r"AIza[0-9A-Za-z_\-]{35}",
    "openai/groq style key": r"\b(sk|gsk)_[A-Za-z0-9]{20,}",
    "github token": r"\bgh[pousr]_[A-Za-z0-9]{30,}",
    "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "aws key": r"\bAKIA[0-9A-Z]{16}\b",
    "secret assignment": r"(?i)(api[_-]?key|secret|token|password)\s*=\s*['\"][A-Za-z0-9_\-]{16,}['\"]",
    "job search": r"(?i)\b(recruiter|hiring manager|job application|interview prep|cover letter)\b",
    "local user path": r"(?i)C:\\Users\\|/home/claude|/mnt/user-data|/sessions/",
    "email address": r"[\w.+-]+@(?!example\.(com|invalid)|users\.noreply\.github\.com)[\w-]+\.[\w.]+",
}
# Private terms (company, employer, school and personal names) live in a git-ignored file so the public script never
# contains them. One regex per line; lines starting with # are comments.
_BLOCK = ROOT / "private" / "blocklist.txt"
if _BLOCK.exists():
    for i, line in enumerate(_BLOCK.read_text(encoding="utf-8").splitlines()):
        if line.strip() and not line.startswith("#"):
            PATTERNS[f"private term {i}"] = "(?i)" + line.strip()
# Allowed occurrences (synthetic test fixtures that intentionally contain these strings), per path and pattern.
ALLOWED_HITS = {
    ("tests/test_ai.py", "email address"), ("tests/test_ai.py", "local user path"), ("tests/test_ai.py", "secret assignment"),
    ("ai/eval/notes.jsonl", "local user path"), ("ai/eval/raw/extract_v1_claude_outputs.json", "local user path"),
    ("ai/eval/raw/extract_v2_claude_outputs.json", "local user path"), ("ai/eval/raw/extract_v3_claude_outputs.json", "local user path"),
    ("scripts/export_public.py", "job search"), ("scripts/export_public.py", "local user path"), ("scripts/export_public.py", "email address"),
    (".streamlit/secrets.toml.example", "secret assignment"),
}


def copy(target: Path) -> list[Path]:
    out = []
    for rel in ALLOW:
        src = ROOT / rel
        if not src.exists():
            raise SystemExit(f"allow-listed path missing: {rel}")
        files = [src] if src.is_file() else [p for p in src.rglob("*") if p.is_file()]
        for f in files:
            if SKIP_PARTS & set(f.parts):
                continue
            dst = target / f.relative_to(ROOT)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dst)
            out.append(dst)
    return out


def scan(target: Path) -> list[str]:
    hits = []
    for f in sorted(target.rglob("*")):
        if not f.is_file() or ".git" in f.parts or f.suffix in {".png", ".gif", ".xlsx"}:
            continue
        rel = f.relative_to(target).as_posix()
        text = f.read_text(encoding="utf-8", errors="replace")
        # Replay records embed prompts; scan them too (they must contain only synthetic content).
        for name, rx in PATTERNS.items():
            for m in re.finditer(rx, text):
                if (rel, name) in ALLOWED_HITS or (rel.startswith("ai/replay/") and name == "local user path"):
                    continue
                line = text.count("\n", 0, m.start()) + 1
                hits.append(f"{rel}:{line}: {name}: {m.group(0)[:40]}")
    return hits


if __name__ == "__main__":
    target = Path(sys.argv[1]).resolve()
    if target.exists() and any(p for p in target.iterdir() if p.name != ".git"):
        for p in target.iterdir():
            if p.name != ".git":
                shutil.rmtree(p) if p.is_dir() else p.unlink()
    target.mkdir(parents=True, exist_ok=True)
    files = copy(target)
    hits = scan(target)
    print(f"copied {len(files)} files to {target}")
    for h in hits:
        print("FLAG", h)
    print("scan:", "clean" if not hits else f"{len(hits)} finding(s)")
    sys.exit(1 if hits else 0)
