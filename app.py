"""RoleGuard AI: the demo screen.   Run with:  streamlit run app.py"""
import difflib

import pandas as pd
import streamlit as st

from roleguard import offline, probe, workspace
from roleguard.agent import RoleGuardAgent, ai_available
from roleguard.config import load_env
from roleguard.odoo_client import admin_session

BASELINE = "baseline"
LOST, GAINED = "background-color: #f8d0d0; color: #7a1010", "background-color: #fde9b8; color: #6b4a00"

st.set_page_config(page_title="RoleGuard AI", layout="wide")
state = st.session_state
for key in ("agent", "report", "verify_report", "after_label", "ticket", "steps"):
    state.setdefault(key, None)


# ───────────────────────── helpers ─────────────────────────

def odoo_ok() -> bool:
    try:
        admin_session(load_env())
        return True
    except Exception:
        return False


def clear_review():
    for key in ("agent", "report", "verify_report", "after_label", "steps"):
        state[key] = None


def cell(before_ids, after_ids, total):
    """Text and colour for one before/after cell."""
    b, a = len(before_ids), len(after_ids)
    if set(before_ids) == set(after_ids):
        return f"{a} of {total}", ""
    arrow = "▼ lost" if a < b else "▲ gained"
    return f"{b} → {a} of {total}  {arrow}", LOST if a < b else GAINED


def impact_table(before: dict, after: dict):
    """Role-by-action table. With two different snapshots it shows before → after."""
    rows, styles = [], []
    for role, b_role in before["roles"].items():
        a_role = after["roles"][role]
        if not (b_role["login_ok"] and a_role["login_ok"]):
            rows.append({"Role": role, "Can open": "login failed"})
            styles.append({"Role": "", "Can open": LOST})
            continue
        for model in before["records"]:
            total = len({**before["records"][model], **after["records"][model]})
            b, a = b_role["models"][model], a_role["models"][model]
            row, style = {"Role": role}, {"Role": ""}
            for column, key in (("Can open", "read"), ("Can edit", "write"), ("Can delete", "unlink")):
                row[column], style[column] = cell(b[key], a[key], total)
            if b["create"] == a["create"]:
                row["Can create"], style["Can create"] = ("yes" if a["create"] else "no"), ""
            else:
                row["Can create"] = "no → yes  ▲ gained" if a["create"] else "yes → no  ▼ lost"
                style["Can create"] = GAINED if a["create"] else LOST
            b_f, a_f = set(b["sensitive_visible"]), set(a["sensitive_visible"])
            row["Sees sensitive fields"] = ", ".join(sorted(a_f)) or "none"
            style["Sees sensitive fields"] = "" if b_f == a_f else (GAINED if a_f - b_f else LOST)
            rows.append(row)
            styles.append(style)
    frame = pd.DataFrame(rows)
    return frame.style.apply(lambda _: pd.DataFrame(styles, index=frame.index, columns=frame.columns), axis=None)


def show_table(before_label, after_label):
    before, after = probe.load_snapshot(before_label), probe.load_snapshot(after_label)
    st.dataframe(impact_table(before, after), hide_index=True, width="stretch")


def run_with_steps(title, work):
    """Run work(on_step) and show each agent step as it happens."""
    steps = []
    with st.status(title, expanded=True) as status:
        def on_step(kind, text):
            steps.append((kind, text))
            if kind == "tool":
                st.write(f"**{text}**")
            elif kind == "probe":
                st.caption(text)
            else:
                st.info(text)
        result = work(on_step)
        status.update(label=f"{title}: done", state="complete", expanded=False)
    state.steps = (state.steps or []) + steps
    return result


# ───────────────────────── page ─────────────────────────

st.title("RoleGuard AI")
st.caption("Know who gains or loses access before your change goes live.")

with st.sidebar:
    st.subheader("Status")
    connected = odoo_ok()
    st.write("Test Odoo:", "connected" if connected else "NOT reachable")
    st.write("AI agent:", "on" if ai_available() else "off (offline mode: checks only)")
    st.divider()
    if st.button("Reset demo to the healthy state", disabled=not connected):
        with st.spinner("Restoring the original rules and retaking the baseline"):
            workspace.reset_code()
            workspace.upgrade_module()
            probe.take_snapshot(BASELINE)
        clear_review()
        st.rerun()

if not connected:
    st.error("The test Odoo is not reachable. Start it with `python run_odoo.py serve`, then reload this page.")
    st.stop()

# Step 1 ─ baseline
st.header("1. The healthy system")
if not probe.snapshot_exists(BASELINE):
    st.write("Take a snapshot of what every role can do while the system is healthy.")
    if st.button("Take baseline snapshot", type="primary"):
        with st.spinner("Logging in as every role"):
            probe.take_snapshot(BASELINE)
        st.rerun()
    st.stop()
baseline = probe.load_snapshot(BASELINE)
st.write(f"Baseline taken at {baseline['taken_at'].replace('T', ' ')}. "
         "RoleGuard logged in as each role and recorded what it can really do.")
show_table(BASELINE, BASELINE)

# Step 2 ─ the change
st.header("2. The developer's change")
scenarios = workspace.list_scenarios()
choice = st.selectbox(
    "Pick a prepared change, or edit the security files yourself",
    ["I edited the files myself"] + [s["title"] for s in scenarios],
)
picked = next((s for s in scenarios if s["title"] == choice), None)
if picked and st.button("Apply this change to the code"):
    workspace.apply_scenario(picked["id"])
    clear_review()
    state.ticket = picked["ticket"]
    st.rerun()

diff = workspace.code_diff()
ticket = st.text_area("What the change is meant to do (the ticket)", value=state.ticket or "", height=70)
if diff:
    st.code(diff, language="diff")
else:
    st.info("No change in the code yet. Apply a prepared change above, or edit a file under "
            "addons/roleguard_demo/security/.")

# Step 3 ─ the review
st.header("3. RoleGuard review")
if st.button("Run RoleGuard", type="primary", disabled=not diff):
    clear_review()
    if ai_available():
        state.agent = RoleGuardAgent()

        def work(on_step):
            state.agent.on_step = on_step
            return state.agent.review_change(ticket)
        state.report = run_with_steps("RoleGuard agent is working", work)
        state.after_label = (state.agent.last_comparison or {}).get("after")
    else:
        state.report, comparison = run_with_steps("Checking every role (offline mode)", offline.review_change)
        state.after_label = comparison["after"]

if state.report:
    if state.after_label:
        st.subheader("Who is affected")
        show_table(BASELINE, state.after_label)
        st.caption("Red = access lost. Amber = access gained. Compared with the healthy baseline.")
    st.subheader("Report")
    st.markdown(state.report)

# Step 4 ─ the fix, with a human in the loop
agent = state.agent
if agent and agent.proposed_fix:
    fix = agent.proposed_fix
    st.header("4. Proposed fix (needs your approval)")
    st.write(fix["explanation"])
    current = workspace.read_file(fix["path"])
    st.code("".join(difflib.unified_diff(
        current.splitlines(keepends=True), fix["new_content"].splitlines(keepends=True),
        "current " + fix["path"], "proposed " + fix["path"])), language="diff")
    approve, reject = st.columns(2)
    if approve.button("Approve and verify", type="primary"):
        workspace.write_file(fix["path"], fix["new_content"])

        def work(on_step):
            agent.on_step = on_step
            return agent.verify_fix()
        state.verify_report = run_with_steps("Applying the fix and checking every role again", work)
        st.rerun()
    reason = reject.text_input("Reason (optional)", label_visibility="collapsed", placeholder="Reason for rejecting")
    if reject.button("Reject and ask for another fix"):
        def work(on_step):
            agent.on_step = on_step
            return agent.fix_rejected(reason)
        state.report = run_with_steps("RoleGuard agent is reworking the fix", work)
        st.rerun()

if state.verify_report:
    st.header("5. After the fix")
    if probe.snapshot_exists("after_fix"):
        show_table(BASELINE, "after_fix")
    st.markdown(state.verify_report)
