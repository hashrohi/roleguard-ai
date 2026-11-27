"""The RoleGuard agent: the AI model plans the check, calls the tools below, explains
the impact and proposes a fix. It never applies a fix itself; a human approves.

It talks to any provider that offers an OpenAI-compatible chat API with tool calling
(Google Gemini, Groq, OpenRouter, OpenAI, a local Ollama). The provider is chosen in
.env with LLM_BASE_URL, LLM_API_KEY and LLM_MODEL. The loop is a plain tool loop so
every step can be shown on screen.
"""
import json

from openai import APIError, OpenAI, RateLimitError

from . import probe, workspace
from .config import load_env, load_targets

BASELINE = "baseline"
MAX_TURNS = 20  # safety stop for the agent loop

SYSTEM_PROMPT = """You are RoleGuard, an access-impact reviewer for an Odoo ERP/CRM system.

A developer has changed the access rules (access rights or record rules) of a module. Your job \
is to find out, before the change goes live, which roles gain or lose access because of it, and \
to say so in plain language that a project manager can follow.

How the setup works:
- A snapshot named "baseline" was taken while the system was healthy. It records what every \
role could really do.
- The developer's change is in the working tree. It only takes effect in the test database \
after you load it with load_change_into_test_system.
- run_access_probe logs in as every role and records what each one can open, edit, delete and \
create, and which sensitive fields it can see. compare_snapshots then gives you the exact \
differences between two snapshots.

Ground every statement about who can do what in probe and comparison results. Reading the \
rules lets you explain WHY something changed, but only a probe shows WHAT changed, because \
Odoo combines rules in ways that are easy to misjudge (a rule with no group applies to everyone \
and is AND-ed with the others; rules that share a group are OR-ed).

Judge each difference against what the change was meant to do. A difference the ticket asked \
for is the intended effect; anything else is a side effect. Read the ticket literally: if it \
asks that a role can see records and the role can now also edit or delete them, the extra edit \
or delete access is a side effect. Also say so when the change fails to deliver what the ticket \
asked for.

When there are side effects, or the intent is not met, work out a corrected version of the \
changed file and submit it with propose_fix. Give the complete new file content. The fix is \
only written to disk after a human approves it, so after proposing, write the full final \
report about the change as it stands and end your turn. When you are \
later told that an approved fix is on disk, load it, probe again under the label "after_fix", \
compare it with the baseline and report whether the result is now exactly the intended effect.

When the change has only its intended effect, say it is safe and do not propose anything.

Write the final report in Markdown, in this order:
1. Verdict: one line starting with SAFE, RISK or BROKEN.
2. What the change was meant to do, and whether it does.
3. Who is affected: one line per affected role, saying what they could do before and what \
they can do now, with the numbers from the comparison.
4. Why it happened: the rule mechanics, in two or three sentences.
5. The fix you proposed, in one or two sentences.
Use the role names and record counts exactly as the tools return them. Keep it short."""

TOOLS = [
    {
        "name": "get_code_change",
        "description": "Return the developer's uncommitted change to the module as a unified diff. "
                       "Call this first to see what was changed. Empty when the change was made "
                       "from the Odoo screens instead of in code.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "read_file",
        "description": "Read one file of the module, for example a security XML or the access CSV. "
                       "Use it to see the full current content before writing a fix.",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "Path relative to the project root, starting with addons/"}},
            "required": ["path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_roles_and_models",
        "description": "List the roles that can be probed and the models (with their sensitive fields) that are checked.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "load_change_into_test_system",
        "description": "Reload the module in the TEST database so the security files on disk take effect. "
                       "Needed after the developer's change and again after an approved fix.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "run_access_probe",
        "description": "Log in to the test system as every role and record what each one can really open, edit, "
                       "delete and create, and which sensitive fields it sees. Saves the result as a snapshot "
                       "under the given label and returns the role-by-action table. Read-only: it changes no data.",
        "input_schema": {
            "type": "object",
            "properties": {"label": {"type": "string", "description": "Snapshot name, e.g. after_change or after_fix"}},
            "required": ["label"],
            "additionalProperties": False,
        },
    },
    {
        "name": "compare_snapshots",
        "description": "Compare two snapshots. Returns every role whose real access differs (gained or lost, with "
                       "counts and example records) and the access rules that were added, removed or modified.",
        "input_schema": {
            "type": "object",
            "properties": {
                "before": {"type": "string", "description": "Usually baseline"},
                "after": {"type": "string"},
            },
            "required": ["before", "after"],
            "additionalProperties": False,
        },
    },
    {
        "name": "propose_fix",
        "description": "Submit a corrected version of one module file for human approval. Nothing is written "
                       "until a human approves. Give the complete new content of the file.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File to replace, relative to the project root"},
                "new_content": {"type": "string", "description": "Complete new content of the file"},
                "explanation": {"type": "string", "description": "One or two plain sentences on what the fix changes and why"},
            },
            "required": ["path", "new_content", "explanation"],
            "additionalProperties": False,
        },
    },
]

STEP_LABEL = {
    "get_code_change": "Reading the developer's change",
    "read_file": "Reading a module file",
    "list_roles_and_models": "Listing the roles and models to check",
    "load_change_into_test_system": "Loading the change into the test system",
    "run_access_probe": "Logging in as every role and testing access",
    "compare_snapshots": "Comparing before and after",
    "propose_fix": "Proposing a fix for approval",
}


class RoleGuardAgent:
    """One review conversation. Keep the object alive to continue after a fix is approved."""

    def __init__(self, on_step=None):
        env = load_env()
        # Several models may be listed, separated by commas. When one hits its free-tier
        # limit the agent moves on to the next for the rest of the run.
        self.models = [m.strip() for m in env["LLM_MODEL"].split(",") if m.strip()]
        # Free tiers answer 429 when the per-minute limit is hit; the SDK waits and retries.
        # The timeout stops a hung request from freezing the demo.
        self.client = OpenAI(api_key=env["LLM_API_KEY"], base_url=env["LLM_BASE_URL"],
                             max_retries=3, timeout=90)
        self.tools = [{"type": "function", "function": {
            "name": t["name"], "description": t["description"], "parameters": t["input_schema"]}} for t in TOOLS]
        self.on_step = on_step or (lambda kind, text: None)
        self.messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        self.proposed_fix = None      # {"path", "new_content", "explanation"} awaiting approval
        self.last_comparison = None   # result of the latest compare_snapshots call

    # ── public entry points ──

    def review_change(self, ticket: str) -> str:
        self.messages.append({"role": "user", "content": (
            "Review the access change that is now in the working tree.\n\n"
            f"What the change was meant to do (the ticket): {ticket or 'not given; infer it from the change'}"
        )})
        return self._run()

    def verify_fix(self) -> str:
        self.proposed_fix = None
        self.messages.append({"role": "user", "content": (
            "A human approved your fix and it has been written to disk. Verify it now."
        )})
        return self._run()

    def fix_rejected(self, reason: str) -> str:
        self.proposed_fix = None
        self.messages.append({"role": "user", "content": (
            f"The human rejected your fix. Their reason: {reason or 'none given'}. Propose a better one."
        )})
        return self._run()

    # ── the agent loop ──

    def _run(self) -> str:
        for _ in range(MAX_TURNS):
            try:
                response = self.client.chat.completions.create(
                    model=self.models[0], messages=self.messages, tools=self.tools)
            except RateLimitError:
                limited = self.models.pop(0)
                if not self.models:
                    return f"Stopped: the usage limit of the AI model ({limited}) is reached and no other model is configured."
                self.on_step("note", f"{limited} reached its usage limit; continuing with {self.models[0]}.")
                continue
            except APIError as error:
                return f"Stopped: the AI model returned an error ({type(error).__name__})."
            choice = response.choices[0]
            message = choice.message
            # Keep the assistant message exactly as returned (some providers attach extra fields).
            self.messages.append(message.model_dump(exclude_none=True))
            text = (message.content or "").strip()

            if not message.tool_calls:
                if choice.finish_reason == "length":
                    text += " (The answer was cut off at the length limit.)"
                return text

            if text:
                self.on_step("note", text)
            for call in message.tool_calls:
                name = call.function.name
                self.on_step("tool", STEP_LABEL.get(name, name))
                try:
                    output = self._execute(name, json.loads(call.function.arguments or "{}"))
                except Exception as error:  # report the failure to the model instead of crashing
                    output = f"Tool failed: {error}"
                self.messages.append({"role": "tool", "tool_call_id": call.id, "content": output})
        return "Stopped: the agent used its maximum number of steps without finishing."

    def _execute(self, name: str, args: dict) -> str:
        if name == "get_code_change":
            return workspace.code_diff() or "No code change in the working tree."
        if name == "read_file":
            return workspace.read_file(args["path"])
        if name == "list_roles_and_models":
            targets = load_targets()
            return json.dumps({"roles": [r["role"] for r in targets["roles"]], "models": targets["models"]})
        if name == "load_change_into_test_system":
            return workspace.upgrade_module()
        if name == "run_access_probe":
            if args["label"] == BASELINE:
                return "The baseline snapshot is protected. Use another label."
            snapshot = probe.take_snapshot(args["label"], lambda text: self.on_step("probe", text))
            return json.dumps(probe.matrix(snapshot))
        if name == "compare_snapshots":
            self.last_comparison = probe.compare(
                probe.load_snapshot(args["before"]), probe.load_snapshot(args["after"]))
            return json.dumps(self.last_comparison)
        if name == "propose_fix":
            workspace.read_file(args["path"])  # raises if the path is outside addons/ or missing
            self.proposed_fix = dict(args)
            return ("Fix recorded; it is waiting for human approval. Now write the complete final report "
                    "(all five parts) about the change as it stands, then end your turn.")
        return f"Unknown tool {name}"


def ai_available() -> bool:
    env = load_env()
    return all(env.get(key) for key in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL"))
