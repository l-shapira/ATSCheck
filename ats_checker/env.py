"""Load KEY=VALUE pairs from a project-root .env into os.environ (never overrides, never prints)."""
import os
from pathlib import Path


def load_env() -> None:
    for d in (Path.cwd(), Path(__file__).resolve().parent.parent):
        f = d / ".env"
        if f.is_file():
            for line in f.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip("\"'"))
            return
