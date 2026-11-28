"""RoleGuard AI: the screen.   Run with:  streamlit run app.py

Two ways to use it:
- Code change (local demo): review a change to a module's security files, with a fix.
- Any Odoo by URL: check a running application with only its address and test logins.
"""
import difflib

import pandas as pd
import streamlit as st

from roleguard import llm, offline, probe, remote, workspace
from roleguard.agent import RoleGuardAgent
from roleguard.config import load_env, load_targets
from roleguard.odoo_client import admin_session

# Friendly names for the demo models, e.g. rg.loan -> Loan Application.
MODEL_LABELS = {name: cfg.get("label", name) for name, cfg in load_targets()["models"].items()}

BASELINE = "baseline"
LOST, GAINED = "background-color: #f8d0d0; color: #7a1010", "background-color: #fde9b8; color: #6b4a00"
CODE_MODE, URL_MODE = "Code change (local demo)", "Any Odoo by URL (no code access)"

st.set_page_config(page_title="RoleGuard AI", layout="wide")
state = st.session_state
for key in ("agent", "report", "verify_report", "after_label", "ticket", "steps", "llm",
            "remote_target", "remote_before", "remote_after", "remote_report", "remote_revert_log"):
    state.setdefault(key, None)
state.setdefault("model_lists", {})


# ───────────────────────── shared helpers ─────────────────────────

def local_odoo_ok() -> bool:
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
    many_models = len(before["records"]) > 1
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
            if many_models:
                row["Model"], style["Model"] = MODEL_LABELS.get(model, model), ""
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
    frame = pd.DataFrame(rows).fillna("")
    style_frame = pd.DataFrame(styles, index=frame.index, columns=frame.columns).fillna("")
    return frame.style.apply(lambda _: style_frame, axis=None)


def show_table(before: dict, after: dict):
    st.dataframe(impact_table(before, after), hide_index=True, width="stretch")


def run_with_steps(title, work):
    """Run work(on_step) and show each step as it happens."""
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


def ai_sidebar():
    """Choose the AI platform, model and key. The key stays in this browser session only."""
    st.subheader("AI model")
    from_env = llm.from_env()
    options = (["Default RoleGuard AI"] if from_env else []) + list(llm.PLATFORMS)
    platform = st.selectbox("Platform", options)
    if platform == "Default RoleGuard AI":
        state.llm = from_env
        st.caption("Model: " + ", then ".join(from_env["models"]))
        return
    info = llm.PLATFORMS[platform]
    key = st.text_input("API key", type="password", help=info["key_help"], key=f"key_{platform}")
    if st.button("Load the models for this key", disabled=not key):
        try:
            state.model_lists[platform] = llm.list_models(llm.make(platform, key, "x"))
        except Exception as error:
            st.warning(f"Could not list the models ({type(error).__name__}). Type the model name instead.")
    names = state.model_lists.get(platform)
    if names:
        model = st.selectbox("Model", names, key=f"model_pick_{platform}")
    else:
        model = st.text_input("Model", placeholder=info["example"], key=f"model_{platform}")
    state.llm = llm.make(platform, key, model) if key and model else None
    st.caption("AI agent: on" if state.llm else "Enter a key and a model to turn the AI on. "
               "Without them the checks still run, with no explanation or fix.")


# ───────────────────────── mode 1: code change (local demo) ─────────────────────────

def page_code_mode():
    if not local_odoo_ok():
        st.error("The local test Odoo is not reachable. Start it with `python run_odoo.py serve` and reload, "
                 f"or switch to **{URL_MODE}** in the sidebar.")
        return

    st.header("1. The healthy system")
    if not probe.snapshot_exists(BASELINE):
        st.write("Take a snapshot of what every role can do while the system is healthy.")
        if st.button("Take baseline snapshot", type="primary"):
            with st.spinner("Logging in as every role"):
                probe.take_snapshot(BASELINE)
            st.rerun()
        return
    baseline = probe.load_snapshot(BASELINE)
    st.write(f"Baseline taken at {baseline['taken_at'].replace('T', ' ')}. "
             "RoleGuard logged in as each role and recorded what it can really do.")
    show_table(baseline, baseline)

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

    st.header("3. RoleGuard review")
    if not state.llm:
        st.caption("No AI key entered (see the sidebar): the checks will run without the explanation and the fix.")
    if st.button("Run RoleGuard", type="primary", disabled=not diff):
        clear_review()
        if state.llm:
            state.agent = RoleGuardAgent(state.llm)

            def work(on_step):
                state.agent.on_step = on_step
                return state.agent.review_change(ticket)
            state.report = run_with_steps("RoleGuard agent is working", work)
            state.after_label = (state.agent.last_comparison or {}).get("after")
        else:
            state.report, comparison = run_with_steps("Checking every role (no AI)", offline.review_change)
            state.after_label = comparison["after"]

    if state.report:
        if state.after_label:
            st.subheader("Who is affected")
            show_table(baseline, probe.load_snapshot(state.after_label))
            st.caption("Red = access lost. Amber = access gained. Compared with the healthy baseline.")
        st.subheader("Report")
        st.markdown(state.report)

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
        reason = reject.text_input("Reason (optional)", label_visibility="collapsed",
                                   placeholder="Reason for rejecting")
        if reject.button("Reject and ask for another fix"):
            def work(on_step):
                agent.on_step = on_step
                return agent.fix_rejected(reason)
            state.report = run_with_steps("RoleGuard agent is reworking the fix", work)
            st.rerun()

    if state.verify_report:
        st.header("5. After the fix")
        if probe.snapshot_exists("after_fix"):
            show_table(baseline, probe.load_snapshot("after_fix"))
        st.markdown(state.verify_report)


# ───────────────────────── mode 2: any Odoo by URL ─────────────────────────

def page_url_mode():
    st.header("1. Connect to the application")
    st.write("Give the address of a running Odoo and one test login per role. RoleGuard only reads: "
             "it logs in, searches and asks Odoo what each user may do. The one exception is the "
             "Revert button, which restores access rules when you ask for it. Use a test or staging "
             "system and test accounts.")
    env = load_env()
    demo = None
    if env.get("ODOO_URL") and st.checkbox("Fill in the local demo system"):
        local = probe.default_target()
        demo = {"url": local["url"], "db": local["db"], "login": local["admin_login"],
                "password": local["admin_password"], "models": ", ".join(local["models"]),
                "sensitive": ", ".join(next(iter(local["models"].values())).get("sensitive_fields", [])),
                "roles": local["roles"]}
    demo = demo or {"url": "", "db": "", "login": "", "password": "", "models": "", "sensitive": "", "roles": []}

    left, right = st.columns(2)
    url = left.text_input("Application URL", value=demo["url"], placeholder="https://mycompany.odoo.com")
    db = right.text_input("Database name", value=demo["db"])
    admin_login = left.text_input("Admin login", value=demo["login"])
    admin_password = right.text_input("Admin password or API key", value=demo["password"], type="password")
    models_text = left.text_input("Models to check (technical names, comma-separated)", value=demo["models"],
                                  placeholder="crm.lead, sale.order")
    sensitive_text = right.text_input("Sensitive fields to watch (optional)", value=demo["sensitive"],
                                      placeholder="expected_revenue, phone")
    st.write("One test login per role:")
    roles_frame = pd.DataFrame(demo["roles"] or [{"role": "", "login": "", "password": ""}],
                               columns=["role", "login", "password"])
    roles = st.data_editor(roles_frame, num_rows="dynamic", hide_index=True, width="stretch",
                           key=f"roles_{bool(demo['roles'])}").to_dict("records")

    if st.button("Connect and take the baseline", type="primary"):
        try:
            target = remote.build_target(url, db, admin_login, admin_password, models_text, sensitive_text, roles)
            remote.check_connection(target)
        except ValueError as error:
            st.error(str(error))
            return
        state.remote_target = target
        state.remote_after = state.remote_report = state.remote_revert_log = None
        state.remote_before = run_with_steps(
            "Taking the baseline", lambda on_step: probe.probe_system(
                target, "baseline", lambda text: on_step("probe", text)))

    before, target = state.remote_before, state.remote_target
    if not before:
        return

    st.header("2. The baseline")
    st.write(f"Taken at {before['taken_at'].replace('T', ' ')} from {target['url']}.")
    show_table(before, before)
    failed = [role for role, data in before["roles"].items() if not data["login_ok"]]
    if failed:
        st.warning("These logins were not accepted: " + ", ".join(failed))

    st.header("3. Make the change, then check")
    st.write("Now change the access setup in the application itself (for example under Settings → "
             "Users & Companies → Groups, or Technical → Record Rules), or deploy your release. "
             "Then come back and check the impact.")
    intent = st.text_area("What the change is meant to do (optional)", height=70)
    if st.button("Check the impact", type="primary"):
        try:
            state.remote_after = run_with_steps(
                "Checking every role again", lambda on_step: probe.probe_system(
                    target, "after", lambda text: on_step("probe", text)))
        except Exception as error:
            st.error(f"The application could not be checked ({type(error).__name__}).")
            return
        comparison = probe.compare(before, state.remote_after)
        state.remote_report = offline.report(comparison)
        if state.llm and comparison["findings"]:
            try:
                with st.spinner("The AI model is writing the explanation"):
                    state.remote_report = llm.explain(state.llm, comparison, intent)
            except Exception as error:
                st.warning(f"The AI model could not be used ({type(error).__name__}); showing the facts only.")

    if state.remote_after:
        st.subheader("Who is affected")
        show_table(before, state.remote_after)
        st.caption("Red = access lost. Amber = access gained. Compared with the baseline.")
        st.subheader("Report")
        st.markdown(state.remote_report)
        changes = probe.compare(before, state.remote_after)["rule_changes"]
        if changes:
            with st.expander("Access rules that changed"):
                st.json(changes)
        st.subheader("Decide")
        accept, undo = st.columns(2)
        accept.write("The change is right: compare future changes against the current state.")
        if accept.button("Accept this state as the new baseline"):
            state.remote_before, state.remote_after, state.remote_report = state.remote_after, None, None
            state.remote_revert_log = None
            st.rerun()
        undo.write("The change is wrong: put the access rules back to the baseline. "
                   "This writes to the application.")
        sure = undo.checkbox("Yes, change the access rules in the application", disabled=not changes)
        if undo.button("Revert this change", disabled=not (changes and sure)):
            with st.spinner("Restoring the access rules and checking every role again"):
                state.remote_revert_log = remote.revert(target, before, state.remote_after)
                state.remote_after = probe.probe_system(target, "after_revert")
            left = probe.compare(before, state.remote_after)
            state.remote_report = ("**Reverted.** Every role is back to the baseline." if not left["findings"]
                                   else "**Reverted, but some access still differs from the baseline:**\n\n"
                                   + offline.report(left))
            st.rerun()
        if not changes:
            undo.caption("No access rule on the checked models changed, so there is nothing to revert here. "
                         "If access differs anyway, the cause is elsewhere (for example a user's groups).")
    if state.remote_revert_log:
        st.subheader("What the revert did")
        st.markdown("\n".join(f"- {line}" for line in state.remote_revert_log))


# ───────────────────────── page ─────────────────────────

st.title("RoleGuard AI")
st.caption("Know who gains or loses access before your change goes live.")

has_local = bool(load_env().get("ODOO_URL"))
with st.sidebar:
    mode = st.radio("Mode", [CODE_MODE, URL_MODE] if has_local else [URL_MODE])
    st.divider()
    ai_sidebar()
    if mode == CODE_MODE:
        st.divider()
        if st.button("Reset demo to the healthy state"):
            with st.spinner("Restoring the original rules and retaking the baseline"):
                workspace.reset_code()
                workspace.upgrade_module()
                probe.take_snapshot(BASELINE)
            clear_review()
            st.rerun()

if mode == CODE_MODE:
    page_code_mode()
else:
    page_url_mode()
