"""URL mode: check any running Odoo with only its address and test logins.

No code access is needed. RoleGuard takes a snapshot, someone changes the access setup
in the application (from its Settings screens, or by deploying a release), and a second
snapshot shows who gained or lost access.
"""
from .odoo_client import LoginFailed, target_admin

RECORD_LIMIT = 300  # per model, so a large live database stays quick to check


def build_target(url, db, admin_login, admin_password, models_text, sensitive_text, roles) -> dict:
    """Turn what was typed on the screen into a probe target. Raises ValueError with a
    plain message when something is missing."""
    models = [m.strip() for m in models_text.replace("\n", ",").split(",") if m.strip()]
    sensitive = [f.strip() for f in sensitive_text.replace("\n", ",").split(",") if f.strip()]
    roles = [{"role": str(r.get("role") or r["login"]).strip(), "login": str(r["login"]).strip(),
              "password": str(r.get("password") or "")}
             for r in roles if str(r.get("login") or "").strip() and str(r.get("login")) != "nan"]
    missing = [name for name, value in (("application URL", url), ("database name", db),
                                        ("admin login", admin_login), ("admin password", admin_password),
                                        ("at least one model", models), ("at least one role login", roles))
               if not value]
    if missing:
        raise ValueError("Please fill in: " + ", ".join(missing) + ".")
    if not url.startswith(("http://", "https://")):
        raise ValueError("The application URL must start with http:// or https://")
    return {"url": url.strip(), "db": db.strip(), "admin_login": admin_login.strip(),
            "admin_password": admin_password,
            "models": {m: {"sensitive_fields": sensitive} for m in models},
            "roles": roles, "record_limit": RECORD_LIMIT}


def check_connection(target: dict) -> None:
    """Raise ValueError with a plain message when the application cannot be used."""
    try:
        admin = target_admin(target)
    except LoginFailed:
        raise ValueError("The admin login or password was not accepted.")
    except Exception as error:
        raise ValueError(f"Could not reach the application at that URL ({type(error).__name__}).")
    for model in target["models"]:
        ok, result = admin.try_call(model, "search_count", [])
        if not ok:
            raise ValueError(f"Model '{model}' could not be read: {result}")
