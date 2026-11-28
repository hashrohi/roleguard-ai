"""The access probe: log in as every role and ask Odoo what that user can really do.

This part is plain Python on purpose. Every fact RoleGuard reports comes from
here (a real login and real calls to Odoo), never from the AI model.
The probe is read-only: it searches and asks Odoo's own access checker, and
never creates, edits or deletes a record.
"""
import json
from datetime import datetime

from .config import SNAPSHOT_DIR, load_env, load_targets
from .odoo_client import LoginFailed, Session, target_admin

OPS = ("read", "write", "unlink")


# ───────────────────────── taking a snapshot ─────────────────────────

def default_target() -> dict:
    """The local demo system: connection from .env, roles and models from targets.json."""
    env, targets = load_env(), load_targets()
    return {"url": env["ODOO_URL"], "db": env["ODOO_DB"],
            "admin_login": env["ODOO_ADMIN_LOGIN"], "admin_password": env["ODOO_ADMIN_PASSWORD"],
            "models": targets["models"], "roles": targets["roles"]}


def probe_system(target: dict, label: str, on_progress=None) -> dict:
    """Probe every role on every model of one Odoo system and return the snapshot.

    `target` holds the URL, database, an admin login, the models to check and one test
    login per role. Nothing but that URL is needed: no code and no server access.
    With "record_limit" set, only the first N records of each model are checked.
    """
    admin = target_admin(target)
    models, limit = target["models"], target.get("record_limit")
    snapshot = {
        "label": label,
        "taken_at": datetime.now().isoformat(timespec="seconds"),
        "records": {},
        "config": _security_config(admin, list(models)),
        "roles": {},
    }
    for model, cfg in models.items():
        name_field = cfg.get("name_field", "display_name")
        rows = admin.call(model, "search_read", [], fields=[name_field], order="id", limit=limit)
        snapshot["records"][model] = {str(r["id"]): r[name_field] for r in rows}

    for role in target["roles"]:
        if on_progress:
            on_progress(f"Logging in as {role['role']} and trying each action")
        snapshot["roles"][role["role"]] = _probe_role(target, role, snapshot["records"])

    # The admin account obeys record rules too, so a bad rule can hide records from it.
    # Add every record any role could see, so the totals stay honest.
    if not limit:
        for model in models:
            known = snapshot["records"][model]
            for data in snapshot["roles"].values():
                for rec_id in data.get("models", {}).get(model, {}).get("read", []):
                    known.setdefault(str(rec_id), f"record {rec_id}")
    return snapshot


def take_snapshot(label: str, on_progress=None) -> dict:
    """Probe the local demo system and save the result as snapshots/<label>.json."""
    snapshot = probe_system(default_target(), label, on_progress)
    SNAPSHOT_DIR.mkdir(exist_ok=True)
    (SNAPSHOT_DIR / f"{label}.json").write_text(json.dumps(snapshot, indent=1), encoding="utf-8")
    return snapshot


def load_snapshot(label: str) -> dict:
    return json.loads((SNAPSHOT_DIR / f"{label}.json").read_text(encoding="utf-8"))


def snapshot_exists(label: str) -> bool:
    return (SNAPSHOT_DIR / f"{label}.json").exists()


def _probe_role(target, role, records) -> dict:
    result = {"login": role["login"], "login_ok": True, "models": {}}
    try:
        user = Session(target["url"], target["db"], role["login"], role["password"])
    except LoginFailed:
        result["login_ok"] = False
        return result

    for model, cfg in target["models"].items():
        # 1. Model-level permission (the access-rights table).
        acl = {op: user.can(model, [], op) for op in OPS + ("create",)}

        # 2. Record-level permission (the record rules): which records, exactly?
        # With a record limit, only the sampled records are asked about.
        domain = [("id", "in", [int(i) for i in records[model]])] if target.get("record_limit") else []
        ok, visible = user.try_call(model, "search", domain) if acl["read"] else (True, [])
        visible = visible if ok else []
        per_op = {"read": sorted(visible)}
        for op in ("write", "unlink"):
            per_op[op] = sorted(_allowed_ids(user, model, visible, op)) if acl[op] else []

        # 3. Create is checked at model level only, so the probe never changes any data.
        can_create = acl["create"]

        # 4. Sensitive fields this role is able to see.
        ok, fields = user.try_call(model, "fields_get", attributes=["string"])
        fields = fields if ok else {}
        sensitive_visible = [f for f in cfg.get("sensitive_fields", []) if f in fields]

        result["models"][model] = {**per_op, "create": can_create, "sensitive_visible": sensitive_visible}
    return result


def _allowed_ids(user, model, ids, op) -> list:
    """Which of these records may the user write/delete? Odoo answers yes/no for a whole
    set, so ask about the set and split it in two only when the answer is no."""
    if not ids:
        return []
    if user.can(model, ids, op):
        return list(ids)
    if len(ids) == 1:
        return []
    half = len(ids) // 2
    return _allowed_ids(user, model, ids[:half], op) + _allowed_ids(user, model, ids[half:], op)


def _security_config(admin, models) -> dict:
    """The live access rules as they are in the database right now."""
    try:
        return _read_security_config(admin, models)
    except Exception:  # the login given may not read the rules: carry on without them
        return {"raw": {"ir.rule": {}, "ir.model.access": {}}, "record_rules": {}, "access_rights": {}}


def _read_security_config(admin, models) -> dict:
    rules = admin.call(
        "ir.rule", "search_read", [("model_id.model", "in", models)],
        fields=["name", "model_id", "domain_force", "groups", "active",
                "perm_read", "perm_write", "perm_create", "perm_unlink"],
        context={"active_test": False},
    )
    acls = admin.call(
        "ir.model.access", "search_read", [("model_id.model", "in", models)],
        fields=["name", "model_id", "group_id", "active",
                "perm_read", "perm_write", "perm_create", "perm_unlink"],
        context={"active_test": False},
    )
    group_ids = sorted({g for r in rules for g in r["groups"]})
    group_names = {g["id"]: g["name"] for g in admin.call("res.groups", "read", group_ids, fields=["name"])}

    def perms(row):
        return "".join(letter for letter, key in
                       (("R", "perm_read"), ("W", "perm_write"), ("C", "perm_create"), ("D", "perm_unlink"))
                       if row[key])

    perm_keys = ("perm_read", "perm_write", "perm_create", "perm_unlink")
    return {
        # Exact records, keyed by id: used only to revert a change (see remote.revert).
        "raw": {
            "ir.rule": {str(r["id"]): {
                "name": r["name"], "model_id": r["model_id"][0], "domain_force": r["domain_force"],
                "groups": sorted(r["groups"]), "active": r["active"], **{k: r[k] for k in perm_keys},
            } for r in rules},
            "ir.model.access": {str(a["id"]): {
                "name": a["name"], "model_id": a["model_id"][0],
                "group_id": a["group_id"][0] if a["group_id"] else False,
                "active": a["active"], **{k: a[k] for k in perm_keys},
            } for a in acls},
        },
        "record_rules": {
            r["name"]: {
                "model": r["model_id"][1],
                "applies_to": [group_names[g] for g in r["groups"]] or "EVERYONE (global rule)",
                "domain": r["domain_force"],
                "for_operations": perms(r),
                "active": r["active"],
            } for r in rules
        },
        "access_rights": {
            a["name"]: {
                "model": a["model_id"][1],
                "group": a["group_id"][1] if a["group_id"] else "EVERYONE",
                "allows": perms(a),
                "active": a["active"],
            } for a in acls
        },
    }


# ───────────────────────── reading a snapshot ─────────────────────────

def matrix(snapshot: dict) -> list[dict]:
    """One row per role and model: how many records each action works on."""
    rows = []
    for role, data in snapshot["roles"].items():
        for model, total in ((m, len(r)) for m, r in snapshot["records"].items()):
            if not data["login_ok"]:
                rows.append({"role": role, "model": model, "login": "FAILED"})
                continue
            m = data["models"][model]
            rows.append({
                "role": role, "model": model,
                "can_read": f"{len(m['read'])} of {total}",
                "can_edit": f"{len(m['write'])} of {total}",
                "can_delete": f"{len(m['unlink'])} of {total}",
                "can_create": "yes" if m["create"] else "no",
                "sees_sensitive_fields": ", ".join(m["sensitive_visible"]) or "none",
            })
    return rows


# ───────────────────────── comparing two snapshots ─────────────────────────

ACTION_WORD = {"read": "open", "write": "edit", "unlink": "delete"}


def compare(before: dict, after: dict) -> dict:
    """Every difference in what each role can really do, plus the rule changes behind it."""
    findings = []
    for role, b_role in before["roles"].items():
        a_role = after["roles"].get(role)
        if a_role is None:
            continue
        if b_role["login_ok"] != a_role["login_ok"]:
            findings.append({"role": role, "kind": "lost" if b_role["login_ok"] else "gained",
                             "what": "log in at all"})
            continue
        if not b_role["login_ok"]:
            continue
        for model, b in b_role["models"].items():
            a = a_role["models"][model]
            names = {**after["records"][model], **before["records"][model]}
            total = len(names)
            for op in OPS:
                b_ids, a_ids = set(b[op]), set(a[op])
                for kind, ids in (("lost", b_ids - a_ids), ("gained", a_ids - b_ids)):
                    if ids:
                        findings.append({
                            "role": role, "model": model, "kind": kind,
                            "what": f"{ACTION_WORD[op]} records",
                            "before": f"{len(b_ids)} of {total}", "after": f"{len(a_ids)} of {total}",
                            "examples": [names.get(str(i), str(i)) for i in sorted(ids)[:4]],
                        })
            if b["create"] != a["create"]:
                findings.append({"role": role, "model": model, "kind": "gained" if a["create"] else "lost",
                                 "what": "create records"})
            b_f, a_f = set(b["sensitive_visible"]), set(a["sensitive_visible"])
            for kind, flds in (("lost", b_f - a_f), ("gained", a_f - b_f)):
                if flds:
                    findings.append({"role": role, "model": model, "kind": kind,
                                     "what": "see sensitive fields", "examples": sorted(flds)})
    return {
        "before": before["label"], "after": after["label"],
        "roles_checked": len(before["roles"]),
        "roles_affected": sorted({f["role"] for f in findings}),
        "findings": findings,
        "rule_changes": _config_changes(before["config"], after["config"]),
    }


def _config_changes(before: dict, after: dict) -> list[dict]:
    changes = []
    for section in ("record_rules", "access_rights"):
        b, a = before[section], after[section]
        for name in sorted(set(b) | set(a)):
            if name not in b:
                changes.append({"type": section, "name": name, "change": "added", "now": a[name]})
            elif name not in a:
                changes.append({"type": section, "name": name, "change": "removed", "was": b[name]})
            elif b[name] != a[name]:
                changes.append({"type": section, "name": name, "change": "modified",
                                "was": b[name], "now": a[name]})
    return changes
