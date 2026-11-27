"""The developer's side: the code change, the demo scenarios, and loading a change into Odoo."""
import json
import shutil
import subprocess

from .config import ADDONS_DIR, ROOT, SCENARIO_DIR, load_env, load_targets
from .odoo_client import admin_session


def _git(*args) -> str:
    done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    return done.stdout


def code_diff() -> str:
    """Uncommitted changes under addons/, as a unified diff (new files included)."""
    diff = _git("diff", "--no-color", "--", "addons")
    new_files = [line[3:] for line in _git("status", "--porcelain", "--", "addons").splitlines()
                 if line.startswith("??")]
    for path in new_files:
        diff += f"\n--- new file: {path} ---\n{(ROOT / path).read_text(encoding='utf-8')}"
    return diff.strip()


def _safe_path(relative: str):
    """Only files inside addons/ may be read or written."""
    path = (ROOT / relative).resolve()
    if ADDONS_DIR.resolve() not in path.parents:
        raise ValueError(f"{relative} is outside addons/")
    return path


def read_file(relative: str) -> str:
    return _safe_path(relative).read_text(encoding="utf-8")


def write_file(relative: str, content: str) -> None:
    _safe_path(relative).write_text(content, encoding="utf-8", newline="\n")


def reset_code() -> None:
    """Throw away uncommitted changes under addons/ (back to the healthy baseline)."""
    _git("checkout", "--", "addons")
    _git("clean", "-fdq", "--", "addons")


def upgrade_module() -> str:
    """Make the test Odoo re-read the module's security files from disk."""
    module = load_targets()["module"]
    admin = admin_session(load_env())
    ids = admin.call("ir.module.module", "search", [("name", "=", module)])
    ok, result = admin.try_call("ir.module.module", "button_immediate_upgrade", ids)
    return f"Module {module} reloaded into the test database." if ok else f"Upgrade FAILED: {result}"


def list_scenarios() -> list[dict]:
    scenarios = []
    for folder in sorted(SCENARIO_DIR.iterdir()):
        meta = folder / "scenario.json"
        if meta.exists():
            scenarios.append({"id": folder.name, **json.loads(meta.read_text(encoding="utf-8"))})
    return scenarios


def apply_scenario(scenario_id: str) -> None:
    """Copy a prepared 'developer change' over the module files, starting from a clean state.

    The test database is put back to the original rules first. Otherwise a rule left over
    from an earlier run (for example an approved fix) would mix with the new change.
    """
    reset_code()
    upgrade_module()
    source = SCENARIO_DIR / scenario_id / "files"
    for file in source.rglob("*"):
        if file.is_file():
            target = ADDONS_DIR / file.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, target)
