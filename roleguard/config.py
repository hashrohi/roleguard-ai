"""Settings: the .env file plus the list of roles and models to check."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ADDONS_DIR = ROOT / "addons"
SNAPSHOT_DIR = ROOT / "snapshots"
SCENARIO_DIR = ROOT / "scenarios"
TARGETS_FILE = ROOT / "targets.json"


def load_env() -> dict:
    """Read KEY=VALUE lines from .env; real environment variables win."""
    values = {}
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                values[key.strip()] = value.strip()
    for key in list(values):
        if os.environ.get(key):
            values[key] = os.environ[key]
    return values


def load_targets() -> dict:
    """Which module, models and role logins RoleGuard checks."""
    return json.loads(TARGETS_FILE.read_text(encoding="utf-8"))
