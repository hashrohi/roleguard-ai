# RoleGuard AI

**Know who gains or loses access before your change goes live.**

RoleGuard AI is an AI agent that reviews a change to the access rules of an Odoo ERP/CRM
system. It reads the change, logs in to a test system as every role, finds out what each
role can really do before and after, explains the impact in plain language and proposes a
fix. A human approves the fix before anything is written.

Hackathon track: **Enterprise & HR** (internal process automation).

## The problem

In a system with many roles, a developer changes one access rule to help one role. The
change silently breaks other roles: someone can no longer open their own records, or
someone can now edit data they should only read. Nobody notices until users complain or,
in a bank, until an auditor does. Checking every role by hand after every change takes
hours, so it is mostly skipped.

## What the agent does

```mermaid
flowchart LR
    A[Developer changes<br/>an access rule] --> B[Agent reads the diff<br/>and the ticket]
    B --> C[Loads the change into<br/>the TEST system]
    C --> D[Probe logs in as every role<br/>and tests open / edit / delete / create]
    D --> E[Compares with the<br/>healthy baseline]
    E --> F[Report: who gained or lost<br/>access, and why]
    F --> G[Proposes a fix]
    G --> H{Human approves?}
    H -- yes --> I[Fix written, change reloaded,<br/>every role probed again]
    H -- no --> G
```

Two parts, kept separate on purpose:

| Part | What it does | Why |
|---|---|---|
| **Probe** (plain Python, `roleguard/probe.py`) | Logs in as each role over Odoo's API and records what it can open, edit, delete and create, and which sensitive fields it sees | Every fact in the report comes from a real check, not from the model guessing. The probe is read-only. |
| **Agent** (an AI model with tools, `roleguard/agent.py`) | Reads the diff, decides what to run, calls the probe, judges each difference against the ticket, explains the cause and writes the fix | This is the reasoning a senior developer would do by hand |

### Agent tools

`get_code_change`, `read_file`, `list_roles_and_models`, `load_change_into_test_system`,
`run_access_probe`, `compare_snapshots`, `propose_fix`.

### Safeguards

- The agent can only read and propose. `propose_fix` stores the fix; it is written to disk
  only after a human clicks **Approve**.
- File access is limited to the `addons/` folder.
- The probe never creates, edits or deletes a record.
- It runs against a throw-away test database, never a live one.
- The baseline snapshot cannot be overwritten by the agent.

## Tech stack

| Layer | Used |
|---|---|
| Language | Python 3.11 |
| System under test | Odoo 19 Community + PostgreSQL 16 |
| Connection | Odoo XML-RPC external API |
| AI model | Any model behind an OpenAI-compatible API with tool calling (Google Gemini, Groq, OpenAI, a local Ollama); chosen in `.env` |
| Screen | Streamlit |

No agent framework is used; the tool loop is about 40 lines in `roleguard/agent.py`.

## Setup

1. You need PostgreSQL, Python 3.11 and git.
2. Get Odoo 19 Community and give it its own Python environment (kept apart from the
   agent's environment):

```bash
git clone --depth 1 --branch 19.0 https://github.com/odoo/odoo.git ../odoo19-community
python -m venv .venv-odoo
.venv-odoo/Scripts/pip install -r ../odoo19-community/requirements.txt
```

3. Copy `.env.example` to `.env` and fill in `ODOO_HOME` (the Odoo folder), `ODOO_PYTHON`
   (the Python inside `.venv-odoo`) and the database user. Add `LLM_API_KEY` and `LLM_MODEL`
   to turn the AI agent on (`python cli.py models` lists the model names your key can use),
   or enter them on the screen. Without a key the same checks and tables run, without the
   explanation and the fix.
4. Install the agent and start:

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt     # Linux/macOS: .venv/bin/pip
python run_odoo.py init                           # once: creates the demo database
python run_odoo.py serve                          # leave running in its own terminal
.venv/Scripts/streamlit run app.py                # the demo screen
```

## Demo walk-through

1. **The healthy system**: the baseline table shows what each of the six roles can do.
2. **The developer's change**: pick a prepared change (or edit a file under
   `addons/roleguard_demo/security/` yourself). The diff and the ticket are shown.
3. **Run RoleGuard**: watch the agent's steps, then read the red/amber table and the report.
4. **Approve the fix**: the agent applies it, probes every role again and confirms the result.

Prepared changes (`scenarios/`):

| Change | What the developer wanted | What really happens |
|---|---|---|
| Officers cover for colleagues on leave | Officers see their branch's leads | Officers get nothing new; Marketing, Compliance and Head of Sales lose every lead |
| Marketing fills in the campaign name | Marketing edits one field | Marketing can edit every field of every lead |
| Officers delete their own mistaken leads | Officers delete own leads | Exactly that: a safe change |
| Marketing reports on approved loans | Marketing sees approved and disbursed loan applications | Marketing sees every loan application, including drafts and rejected ones |

The demo app has two models, Bank Leads (`rg.lead`) and Loan Applications (`rg.loan`), so a
review shows the impact on both. The made-up data uses Indian branches, names and rupee amounts.

The same engine also runs from the terminal: `python cli.py` lists the commands.

## Project layout

```
addons/roleguard_demo/   demo Odoo module: bank leads and loan applications, 5 roles, made-up data
roleguard/probe.py       log in as each role, snapshot, compare
roleguard/agent.py       the AI agent and its tools
roleguard/workspace.py   code diff, demo scenarios, module reload
roleguard/offline.py     the same checks without the AI model
roleguard/llm.py         AI platform, model and key settings
roleguard/remote.py      URL mode: check any Odoo by its address
app.py                   Streamlit demo screen
cli.py                   terminal version
scenarios/               prepared "developer changes"
targets.json             which roles and models to check
```

To point RoleGuard at another module, edit `targets.json` (module name, models, one test
login per role).

## Disclosures

- **Third-party components:** Odoo 19 Community (LGPL-3), PostgreSQL, OpenAI Python SDK
  (used as the client for whichever model provider is configured), Streamlit, pandas.
- **AI assistance:** the code was written with an AI coding assistant (Claude Code).
- **Data:** all users, customers, leads and amounts in the demo module are made up. No
  client code or data is used.

## Limits

- "Create" is checked at model level only (the access-rights table), so the probe stays read-only.
- One test login per role is checked; a role whose access depends on other user settings
  needs one login per variant (the demo has two officers in different branches for this).
- A change made in Python (for example the groups on a field) needs an Odoo restart before
  the probe sees it; changes to security XML/CSV do not.

## Two ways to use it

| Mode | What you give it | What you get |
|---|---|---|
| **Code change (local demo)** | A change to a module's security files, on a machine that runs the test Odoo | Full agent: reads the diff, loads it, probes, explains, proposes a fix, re-checks after approval |
| **Any Odoo by URL** | Only the application's address, an admin login and one test login per role | Baseline, then after someone changes access in the application: who gained or lost what, the rules that changed, and an AI explanation |

URL mode needs no code and no server access. After a check you can accept the new state as
the baseline, or revert: RoleGuard then restores the access rules it recorded in the baseline
(modified rules get their old values, added rules are switched off, deleted rules are created
again) and checks every role once more. Apart from that Revert button, which acts only when
you confirm it, URL mode is read-only. It is meant for a test or
staging system with test accounts. Each model is checked on its first 300 records.

## Choosing the AI model on the screen

The sidebar asks for the platform (Google Gemini, OpenAI, Anthropic, xAI, Groq), the API
key and the model. "Load the models for this key" lists the model names that key can use.
The key is held in the browser session only; it is never written to disk. If `.env` holds
a key, it is offered as "Default RoleGuard AI" and selected by default. Only Gemini has been run end to end;
the other platforms use the same OpenAI-compatible client but are untested.

## Hosting the screen

The `Dockerfile` runs the screen on any container host. A hosted copy has no `.env`, so it
shows URL mode only and every visitor enters their own AI key. It can only check an Odoo
that is reachable from the internet; to check an Odoo on your own machine, run RoleGuard
locally or expose that Odoo through a tunnel.
