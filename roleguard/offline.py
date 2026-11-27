"""Offline mode: the same checks without the AI model.

Used when no API key is configured. The probe and the comparison are identical;
only the planning, the plain-language explanation and the fix proposal are missing.
"""
from . import probe, workspace

BASELINE = "baseline"


def review_change(on_step=None) -> tuple[str, dict]:
    on_step = on_step or (lambda kind, text: None)
    on_step("tool", "Loading the change into the test system")
    workspace.upgrade_module()
    on_step("tool", "Logging in as every role and testing access")
    after = probe.take_snapshot("after_change", lambda text: on_step("probe", text))
    on_step("tool", "Comparing before and after")
    comparison = probe.compare(probe.load_snapshot(BASELINE), after)
    return report(comparison), comparison


def report(comparison: dict) -> str:
    findings = comparison["findings"]
    if not findings:
        return "**No change in access.** Every role can do exactly what it could do before."
    lines = [f"**{len(comparison['roles_affected'])} of {comparison['roles_checked']} roles are affected.** "
             "(Offline mode: facts only, no AI explanation or fix.)", ""]
    for f in findings:
        detail = f" ({f['before']} → {f['after']})" if "before" in f else ""
        examples = f", e.g. {', '.join(f['examples'])}" if f.get("examples") else ""
        lines.append(f"- **{f['role']}** {f['kind']} the ability to {f['what']}{detail}{examples}")
    if comparison["rule_changes"]:
        lines += ["", "Rules that changed:"]
        lines += [f"- {c['name']}: {c['change']}" for c in comparison["rule_changes"]]
    return "\n".join(lines)
