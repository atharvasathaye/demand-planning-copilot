import io
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dpc import config as C  # noqa: E402
from dpc.ingest import load_dir, load_from_bytes  # noqa: E402
from dpc.pipeline import build_plan, fit_models  # noqa: E402


def read_files(d: Path) -> dict[str, bytes]:
    return {p.stem: p.read_bytes() for p in sorted(Path(d).glob("*.csv"))}


def mutate(files: dict[str, bytes], name: str, fn) -> dict[str, bytes]:
    """Apply fn to the raw string DataFrame of one file and return new bytes."""
    df = pd.read_csv(io.BytesIO(files[name]), dtype=str, keep_default_na=False)
    df = fn(df)
    out = dict(files)
    out[name] = df.to_csv(index=False).encode()
    return out


@pytest.fixture(scope="session")
def sample_files():
    return read_files(C.SAMPLE_DIR)


@pytest.fixture(scope="session")
def fixture_files():
    return read_files(C.FIXTURE_DIR)


@pytest.fixture(scope="session")
def sample_bundle():
    return load_dir(C.SAMPLE_DIR)


@pytest.fixture(scope="session")
def fixture_bundle():
    return load_dir(C.FIXTURE_DIR)


@pytest.fixture(scope="session")
def sample_models(sample_bundle):
    return fit_models(sample_bundle)


@pytest.fixture(scope="session")
def sample_plan(sample_bundle, sample_models):
    return build_plan(sample_bundle, sample_models)


def codes(bundle):
    return {(i.code, i.severity) for i in bundle.issues}


__all__ = ["load_from_bytes", "mutate", "codes"]
