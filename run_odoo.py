"""Start the test Odoo that RoleGuard checks.

    python run_odoo.py init     # create the demo database and install the demo module
    python run_odoo.py serve    # run the server (leave it running in its own terminal)

Only stock Odoo addons and this project's demo module are loaded.
"""
import os
import subprocess
import sys
from pathlib import Path

from roleguard.config import load_env

ROOT = Path(__file__).resolve().parent


def addons_path(odoo_home: Path) -> str:
    """Stock Odoo addons plus this project's demo module. A standard Odoo checkout keeps
    its apps in <home>/addons and the base module in <home>/odoo/addons."""
    stock = [p for p in (odoo_home / "addons", odoo_home / "odoo" / "addons") if p.is_dir()]
    return ",".join(str(p) for p in [*stock, ROOT / "addons"])


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "serve"
    env = load_env()
    odoo_home = Path(env["ODOO_HOME"])
    port = env["ODOO_URL"].rsplit(":", 1)[-1].strip("/")
    cmd = [
        env.get("ODOO_PYTHON") or sys.executable,
        str(odoo_home / "odoo-bin"),
        f"--addons-path={addons_path(odoo_home)}",
        f"--data-dir={ROOT / '.odoo-data'}",
        f"--database={env['ODOO_DB']}",
        f"--db-filter=^{env['ODOO_DB']}$",
        "--db_host=localhost",
        f"--db_user={env['PG_USER']}",
        f"--db_password={env['PG_PASSWORD']}",
        "--http-interface=127.0.0.1",
        f"--http-port={port}",
        "--max-cron-threads=0",
        "--workers=0",
        "--log-level=warn",
        "--log-handler=odoo.addons.rpc.controllers.xmlrpc:ERROR",
    ]
    if mode == "init":
        cmd += ["--init=base,web,rpc,roleguard_demo", "--without-demo=True", "--stop-after-init"]
    elif mode != "serve":
        print(__doc__)
        return 2
    return subprocess.call(cmd, cwd=odoo_home, env={**os.environ, "PYTHONUTF8": "1"})


if __name__ == "__main__":
    sys.exit(main())
