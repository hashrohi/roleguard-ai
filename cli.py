"""RoleGuard from the terminal (the same engine as the web screen).

    python cli.py baseline              # snapshot the healthy system
    python cli.py scenarios             # list the prepared demo changes
    python cli.py apply 01_branch_cover # put a prepared change into the code
    python cli.py review "ticket text"  # run the review (AI agent, or offline without a key)
    python cli.py reset                 # back to the healthy state
    python cli.py models                # list the AI models your key can use
"""
import sys

from roleguard import offline, probe, workspace
from roleguard.agent import RoleGuardAgent, ai_available


def show(kind, text):
    print(("  - " if kind == "probe" else "> ") + text, flush=True)


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252
    command = argv[1] if len(argv) > 1 else ""
    if command == "baseline":
        for row in probe.matrix(probe.take_snapshot("baseline", lambda t: show("probe", t))):
            print(row)
    elif command == "scenarios":
        for s in workspace.list_scenarios():
            print(f"{s['id']}: {s['title']}\n    ticket: {s['ticket']}")
    elif command == "apply":
        workspace.apply_scenario(argv[2])
        print(workspace.code_diff())
    elif command == "reset":
        workspace.reset_code()
        print(workspace.upgrade_module())
    elif command == "models":
        from openai import OpenAI
        from roleguard.config import load_env
        env = load_env()
        for model in OpenAI(api_key=env["LLM_API_KEY"], base_url=env["LLM_BASE_URL"]).models.list():
            print(model.id)
    elif command == "review":
        ticket = argv[2] if len(argv) > 2 else ""
        if not ai_available():
            print(offline.review_change(show)[0])
            return
        agent = RoleGuardAgent(on_step=show)
        print("\n" + agent.review_change(ticket))
        while agent.proposed_fix:
            fix = agent.proposed_fix
            print(f"\nProposed fix for {fix['path']}: {fix['explanation']}")
            if input("Approve and apply? [y/N] ").strip().lower() != "y":
                break
            workspace.write_file(fix["path"], fix["new_content"])
            print("\n" + agent.verify_fix())
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv)
