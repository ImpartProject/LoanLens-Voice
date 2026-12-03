import os, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("LOG_LEVEL", "CRITICAL")


def make_services(**over):
    from app.config import Settings
    from app.services import build
    tmp = tempfile.mkdtemp(prefix="ll_t_")
    s = Settings()
    s.mock = True
    s.blob_dir = tmp
    s.rate_limit_per_min = 10_000
    for k, v in over.items():
        setattr(s, k, v)
    return build(s, db_path=os.path.join(tmp, "t.db"))


def sample(name: str) -> bytes:
    return (ROOT / "samples" / f"{name}.pdf").read_bytes()
