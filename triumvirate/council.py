"""The planning conversation: Claude, Gemini, and ChatGPT advise; one synthesized reply per turn.

Token economy (v1.2):
  * Advisor gating. Not every message needs three top-tier models. A near-free triage model (or a code-level
    fast path for "yes" / "2" / "skip") decides whether the council convenes or the synthesizer answers alone.
    Turn 1 always convenes; /council and /quick override the decision for the next message.
  * Spec patches. The synthesizer returns only the fields that changed (plus fields to remove); Triumvirate
    merges them into the draft instead of paying for the whole draft spec as output every turn.
  * Bounded history. Advisors and the synthesizer see the last N owner statements; the draft spec carries
    the earlier ones. The spec writer still receives every statement.
"""

from __future__ import annotations

import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from triumvirate.attachments import AttachmentError, AttachmentSet
from triumvirate.estimate import estimate_build
from triumvirate.llm import Router
from triumvirate.pricing import usd
from triumvirate.protocol import ProtocolError, extract_json, prompt_json
from triumvirate.providers.base import ProviderError
from triumvirate.report import estimate_report
from triumvirate.spec import AgentSpec, SpecError
from triumvirate.ui import ConsoleUI
from triumvirate.usage import Budget, BudgetExceeded, WeeklyLimitExceeded

MEMBERS = [
    ("council_claude", "Claude", "architecture, code quality, and keeping the agent simple and maintainable"),
    ("council_gemini", "Gemini", "completeness of requirements, edge cases, data sources, and long documents"),
    ("council_openai", "ChatGPT", "testability, verification, failure modes, misuse, and running cost"),
]

SPEC_FIELDS = {"name", "package", "version", "summary", "purpose", "users", "functions", "capabilities",
               "interface", "requirements", "targets", "side_effect_tier", "permissions", "prohibited_actions",
               "approvals", "credentials", "dependencies", "data_handling", "failure_handling", "backtest",
               "conditions_of_use", "exclusions", "runtime"}

SPEC_SCHEMA = prompt_json({
    "name": "ShortAgentName", "package": "snake_case_package", "version": "1.0.0",
    "summary": "one sentence", "purpose": "...", "users": "...",
    "functions": ["user-facing functions"], "capabilities": ["..."],
    "interface": {"public_api": [{"signature": "pkg.module.func(arg: type) -> type", "behavior": "..."}],
                  "cli": [{"command": "python -m pkg ...", "behavior": "..."}]},
    "requirements": [{"id": "R1", "text": "...", "verification": "test"}],
    "targets": {"latency": "...", "cost_per_run": "..."},
    "side_effect_tier": 0, "permissions": ["..."], "prohibited_actions": ["..."], "approvals": ["..."],
    "credentials": [{"name": "ENV_VAR_NAME", "kind": "api_key|webhook|oauth|connector", "purpose": "...",
                     "where_to_get": "...", "required": True}],
    "dependencies": ["package>=x.y"], "data_handling": ["..."], "failure_handling": ["..."],
    "backtest": {"enabled": False, "description": "...", "command": "python -m pkg.backtest",
                 "metrics": {"metric": ">=0.0"}},
    "conditions_of_use": ["..."], "exclusions": ["..."],
})

HELP = """Commands (type them at the prompt):
  /attach <path>   attach a file or folder (an existing agent to improve, documents, data)
  /files           list attachments        /detach <n>   remove attachment n
  /base <n|none>   choose which attached agent to improve (or none = reference only)
  /spec            show the current draft  /cost         show spending so far
  /council         convene all three advisors on your next message (whatever the triage says)
  /quick           skip the advisors on your next message (Triumvirate answers alone)
  /done            finish and write the full specification
  /quit            leave without building
  \"\"\"              start/end a multi-line message (for pasting long text)"""

# Messages that never need the council: confirmations, choices, numbers, "skip" and the like.
_FAST_ANSWER = re.compile(r"^(?:y|yes|yep|yeah|ok|okay|sure|fine|no|n|nope|skip|none|both|"
                          r"\d+(?:\s*(?:,|and)\s*\d+)*|[a-d]|option\s*\d+|"
                          r"the (?:first|second|third|last) one)[.!]?$", re.I)


def version_tuple(v: str) -> tuple[int, ...]:
    parts = []
    for x in str(v).split("."):
        digits = "".join(ch for ch in x if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts) or (0,)


def apply_spec_patch(draft: dict, updates: object, remove: object, remove_requirements: object = None) -> dict:
    """Merge a synthesizer patch into the draft: changed top-level fields replace their old value whole,
    listed fields are removed, unknown fields are ignored. The draft is never emptied by an empty patch.

    `requirements` is the one field merged by id rather than replaced: an existing id is updated, a new id
    is appended, and an id disappears only through `remove_requirements` - so a patch that lists just the
    new requirement cannot silently drop the ones the owner already stated."""
    out = dict(draft)
    if isinstance(updates, dict):
        for k, v in updates.items():
            if k not in SPEC_FIELDS:
                continue
            if k == "requirements" and isinstance(v, list) and isinstance(out.get("requirements"), list):
                out["requirements"] = _merge_requirements(out["requirements"], v)
            else:
                out[k] = v
    if isinstance(remove, list):
        for k in remove:
            out.pop(str(k), None)
    if isinstance(remove_requirements, list) and isinstance(out.get("requirements"), list):
        gone = {str(x).strip().lower() for x in remove_requirements}
        out["requirements"] = [r for r in out["requirements"] if _req_id(r) not in gone]
    return out


def _req_id(r: object) -> str:
    if isinstance(r, dict):
        return str(r.get("id", "")).strip().lower()
    return ""


def _merge_requirements(old: list, new: list) -> list:
    """Upsert by id; items without an id are appended when not already present verbatim."""
    merged = list(old)
    index = {_req_id(r): i for i, r in enumerate(merged) if _req_id(r)}
    for item in new:
        rid = _req_id(item)
        if rid and rid in index:
            merged[index[rid]] = item
        elif rid:
            index[rid] = len(merged)
            merged.append(item)
        elif item not in merged:
            merged.append(item)
    return merged


@dataclass
class CouncilResult:
    spec: AgentSpec | None = None
    approved: bool = False
    attachments: AttachmentSet | None = None
    spec_path: Path | None = None
    conversation_usd: float = 0.0
    statements: list[str] = field(default_factory=list)
    estimate: object | None = None


TIER_QUESTION = ("Will this agent spend money, place orders or trades, move funds, or send messages, emails or "
                 "posts on your behalf? (type: money, messages, both, or none)")


class Council:
    def __init__(self, router: Router, ui: ConsoleUI, *, attachments: AttachmentSet | None = None,
                 budget: Budget | None = None, specs_dir: Path | None = None, max_turns: int = 30,
                 preflight=None, checkpoint_dir: Path | None = None):
        self.router = router
        self.ui = ui
        self.cfg = router.cfg
        self.attachments = attachments or AttachmentSet(
            max_file_bytes=int(self.cfg.get("attachments", "max_file_bytes", 1_500_000)),
            max_files=int(self.cfg.get("attachments", "max_files", 400)))
        self.budget = budget
        self.specs_dir = specs_dir
        self.max_turns = max_turns
        self.preflight = preflight          # callable(estimate, spec) -> bool; replaces the plain y/n when given
        self.checkpoint_dir = checkpoint_dir
        self.draft: dict = {}
        self.statements: list[str] = []
        self.last_reply = ""
        self.ready = False
        self.spent = 0.0
        self._spent_lock = threading.Lock()
        # v1.2 economy settings
        conv = self.cfg.section("conversation")
        self.advisor_policy = str(conv.get("advisors", "auto")).strip().lower()
        if self.advisor_policy not in {"auto", "always", "never"}:
            self.advisor_policy = "auto"
        self.recent_statements = max(1, int(conv.get("recent_statements", 12)))
        self.last_reply_chars = max(200, int(conv.get("last_reply_chars", 900)))
        self.force_mode: str | None = None        # set by /council or /quick for the next message
        self.turns_with_council = 0
        self.turns_without_council = 0

    def _checkpoint(self) -> None:
        """Save the conversation so far (draft spec and your messages) after every turn."""
        if not self.checkpoint_dir:
            return
        try:
            self.checkpoint_dir.mkdir(parents=True, exist_ok=True)
            (self.checkpoint_dir / "conversation.json").write_text(json.dumps(
                {"saved": datetime.now().isoformat(timespec="seconds"), "statements": self.statements,
                 "draft_spec": self.draft, "last_reply": self.last_reply, "spent_usd": round(self.spent, 4),
                 "turns_with_council": self.turns_with_council,
                 "turns_without_council": self.turns_without_council},
                indent=2, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    # ------------------------------------------------------------------ helpers
    def _call(self, role: str, template: str, **kw):
        c = self.router.call(role, template, stage="conversation", **kw)
        with self._spent_lock:   # three advisors answer in parallel
            self.spent += c.cost_usd
        return c

    def _json(self, completion, *, role: str):
        """JSON from an answer, repaired by the cheap repairer when needed (its cost counts as conversation)."""
        def charge(cost: float) -> None:
            with self._spent_lock:
                self.spent += cost

        return self.router.json_from(completion, stage="conversation", role=role, on_cost=charge)

    def _attachment_context(self) -> str:
        if not self.attachments:
            return "(no files attached)"
        return self.attachments.digest(int(self.cfg.get("attachments", "digest_chars", 6000)))

    def _recent_statements(self) -> str:
        items = self.statements[-self.recent_statements:]
        start = len(self.statements) - len(items) + 1
        text = "\n".join(f"{i}. {s}" for i, s in enumerate(items, start=start))
        if start > 1:
            text = f"(messages 1-{start - 1} are reflected in the draft spec)\n" + text
        return text or "(nothing yet)"

    def _show_attachments(self) -> None:
        self.ui.data("attachments", {"listing": self.attachments.listing(), "state": self.attachments.to_state(),
                                     "items": self.attachments.items_view()})

    def analyze_attachments(self) -> None:
        if not self.attachments or self.attachments.analysis is not None:
            return
        self.ui.status("reading attached files once (Gemini long-context analyst)")
        text = self.attachments.analysis_input(int(self.cfg.get("attachments", "analysis_chars", 400_000)))
        try:
            c = self._call("attachment_analyst", "analyze_attachments", note=self.attachments.note or "(none)",
                           files=text)
            self.attachments.analysis = self._json(c, role="attachment_analyst")
        except (ProtocolError, ProviderError, WeeklyLimitExceeded) as exc:
            self.ui.say(f"(Could not analyse attachments: {exc}. The council will use file summaries instead.)")
            self.attachments.analysis = {"briefing": ""}
            return
        brief = str(self.attachments.analysis.get("briefing", "")).strip()
        if brief:
            self.ui.say("\nWHAT I FOUND IN YOUR FILES\n" + brief + "\n")
            self.ui.data("briefing", {"text": brief, "analysis": self.attachments.analysis})
        base = self.attachments.base
        if base and base.spec and not self.draft:
            prev = dict(base.spec)
            major, _, rest = str(prev.get("version", "1.0.0")).partition(".")
            minor = rest.split(".")[0] if rest else "0"
            prev["version"] = f"{major}.{int(minor) + 1 if minor.isdigit() else 1}.0"
            self.draft = prev
            self.ui.say(f"Loaded the previous specification of {prev.get('name')} as the starting point "
                        f"for version {prev['version']}.")
            self.ui.data("draft", {"draft": self.draft, "source": "previous version"})

    def _handle_command(self, text: str) -> bool:
        """Returns True if the text was a command (handled)."""
        cmd, _, arg = text.strip().partition(" ")
        cmd = cmd.lower()
        if cmd == "/help":
            self.ui.say(HELP)
        elif cmd == "/attach":
            if not arg:
                self.ui.say("Usage: /attach C:\\path\\to\\folder-or-file")
                return True
            try:
                att = self.attachments.add(arg)
            except AttachmentError as exc:
                self.ui.say(str(exc))
                return True
            self.ui.say(f"Attached {att.source} ({len(att.files)} files)."
                        + (" Detected an existing agent - Triumvirate will build an improved version of it."
                           if self.attachments.base is att else ""))
            if att.skipped_secrets:
                self.ui.say(f"Skipped secret files (never read or sent): {', '.join(att.skipped_secrets[:6])}")
            self.ui.say("Note: attached file contents (with keys in common formats redacted) are sent to the three AI vendors.")
            self._show_attachments()
            self.analyze_attachments()
        elif cmd == "/files":
            self.ui.say(self.attachments.listing())
        elif cmd == "/detach":
            try:
                removed = self.attachments.remove(int(arg) - 1)
                self.ui.say(f"Removed {removed.source}.")
                self._show_attachments()
            except (ValueError, IndexError):
                self.ui.say("Usage: /detach <number from /files>")
        elif cmd == "/base":
            try:
                self.attachments.set_base(None if arg.strip().lower() in {"none", ""} else int(arg) - 1)
                self.ui.say(self.attachments.listing())
            except (ValueError, AttachmentError) as exc:
                self.ui.say(str(exc))
        elif cmd == "/spec":
            self.ui.say(json.dumps(self.draft, indent=2) if self.draft else "(no draft yet)")
        elif cmd == "/cost":
            self.ui.say(f"Planning conversation so far: {usd(self.spent)} "
                        f"({self.turns_with_council} turn(s) with the full council, "
                        f"{self.turns_without_council} answered directly)")
        elif cmd == "/council":
            self.force_mode = "council"
            self.ui.say("All three advisors will be convened for your next message.")
        elif cmd == "/quick":
            self.force_mode = "answer"
            self.ui.say("Triumvirate will answer your next message directly, without convening the advisors.")
        else:
            return False
        return True

    # ------------------------------------------------------------------ main loop
    def run(self, first_message: str | None = None) -> CouncilResult:
        self.ui.say("TRIUMVIRATE - planning conversation (Claude + Gemini + ChatGPT)\n")
        self.ui.say("Describe the agent you want, or attach an existing agent to improve.\n" + HELP + "\n")
        if self.attachments:
            self.ui.say("Attached:\n" + self.attachments.listing())
            self._show_attachments()
            self.analyze_attachments()
        pending = first_message
        turns = 0
        try:
            while turns < self.max_turns:
                text = pending if pending is not None else self.ui.ask("\nYou> ")
                pending = None
                if not text.strip():
                    continue
                low = text.strip().lower()
                if low in {"/quit", "/exit"}:
                    return CouncilResult(attachments=self.attachments, conversation_usd=self.spent,
                                         statements=self.statements)
                if low == "/done":
                    if not self.draft and not self.statements:
                        self.ui.say("Tell me about the agent first.")
                        continue
                    return self.finalize()
                if text.strip().startswith("/") and self._handle_command(text):
                    continue
                turns += 1
                self.statements.append(text.strip())
                self._turn(text.strip(), turns)
                if self.ready:
                    self.ui.say("\n(The council has enough to write the full specification. "
                                "Type /done to finish, or keep refining.)")
            self.ui.say("Reached the conversation turn limit; writing the specification now.")
            return self.finalize()
        except BudgetExceeded as exc:
            self.ui.say(f"\nStopped: {exc}\nRaise [budget] max_usd_per_conversation in the config to continue.")
            return CouncilResult(attachments=self.attachments, conversation_usd=self.spent, statements=self.statements)

    # ------------------------------------------------------------------ advisor gating
    def decide_mode(self, message: str, turn: int) -> tuple[str, str]:
        """('council' | 'answer', reason). Free fast paths first; the triage model only when needed."""
        if self.force_mode:
            mode, self.force_mode = self.force_mode, None
            return mode, "you asked for it (/council or /quick)"
        if self.advisor_policy == "always":
            return "council", "settings: advisors = always"
        if self.advisor_policy == "never":
            return "answer", "settings: advisors = never"
        if turn == 1 or not self.draft:
            return "council", "first turn"
        if _FAST_ANSWER.match(message.strip()):
            return "answer", "a short answer or choice"
        if not self.cfg.has_role("turn_triager"):
            return "council", "no triage model configured"
        try:
            c = self._call("turn_triager", "triage", last_reply=self.last_reply[:self.last_reply_chars],
                           draft_fields=", ".join(sorted(self.draft)) or "(none)", user_message=message[:4000])
            data = extract_json(c.text)
            mode = str(data.get("mode", "council")).strip().lower()
            reason = str(data.get("reason", ""))[:120]
            if mode not in {"council", "answer"}:
                mode, reason = "council", "triage answer unclear"
            return mode, reason or ("triage: new material" if mode == "council" else "triage: an answer")
        except (ProtocolError, ProviderError, WeeklyLimitExceeded, BudgetExceeded, AttributeError):
            return "council", "triage unavailable"

    def _turn(self, message: str, turn: int) -> None:
        draft_json = json.dumps(self.draft, separators=(",", ":"), ensure_ascii=False) if self.draft else "{}"
        context = "ATTACHED FILES:\n" + self._attachment_context()
        mode, reason = self.decide_mode(message, turn)
        usable: dict[str, dict] = {}
        if mode == "council":
            self.turns_with_council += 1
            self.router.event("conversation", "advisors_convened", turn=turn, reason=reason)
            self.ui.status("Claude, Gemini and ChatGPT are considering your message")
            self.ui.data("advisors", {"turn": turn, "convened": True, "reason": reason, "members": [m[1] for m in MEMBERS]})
            notes: dict[str, dict] = {}

            def ask(member):
                role, label, perspective = member
                try:
                    c = self._call(role, "council_member", context=context, perspective=perspective,
                                   draft_spec=draft_json, last_reply=self.last_reply[:self.last_reply_chars],
                                   user_message=message)
                    return label, self._json(c, role=role)
                except (ProtocolError, ProviderError, WeeklyLimitExceeded) as exc:
                    return label, {"error": str(exc)[:200]}

            with ThreadPoolExecutor(max_workers=3) as pool:
                for label, note in pool.map(ask, MEMBERS):
                    notes[label] = note
            failed = [k for k, v in notes.items() if not isinstance(v, dict) or "error" in v]
            if failed:
                self.ui.say(f"(Advisor(s) unavailable this turn: {', '.join(failed)})")
            usable = {k: v for k, v in notes.items() if isinstance(v, dict) and "error" not in v}
            if not usable:
                self.ui.say("No advisor could respond. Check your API keys with: python -m triumvirate doctor --ping")
                return
        else:
            self.turns_without_council += 1
            self.router.event("conversation", "advisors_skipped", turn=turn, reason=reason)
            self.ui.status(f"answering directly ({reason})")
            self.ui.data("advisors", {"turn": turn, "convened": False, "reason": reason, "members": []})
        notes_text = prompt_json(usable) if usable else "(none this turn)"
        try:
            c = self._call("synthesizer", "synthesizer", context=context, turn=turn,
                           statements=self._recent_statements(),
                           draft_spec=draft_json, last_reply=self.last_reply[:self.last_reply_chars],
                           notes=notes_text)
            data = self._json(c, role="synthesizer")
            if not isinstance(data, dict) or not str(data.get("reply", "")).strip():
                raise ProtocolError("synthesizer answer is not a JSON object with a reply")
            reply = str(data.get("reply", "")).strip()
            if isinstance(data.get("draft_spec"), dict) and data["draft_spec"]:
                # an older prompt override may still send the whole draft; accept it
                self.draft = {k: v for k, v in data["draft_spec"].items() if k in SPEC_FIELDS}
            else:
                self.draft = apply_spec_patch(self.draft, data.get("spec_updates"), data.get("remove_fields"),
                                              data.get("remove_requirements"))
            self.ready = bool(data.get("ready"))
        except (ProtocolError, ProviderError, WeeklyLimitExceeded):
            if usable:
                qs = [q for n in usable.values() for q in n.get("questions", [])][:3]
                reply = "A few questions from the council:\n" + "\n".join(f"- {q}" for q in qs)
                for n in usable.values():
                    if isinstance(n.get("spec_updates"), dict):
                        self.draft = apply_spec_patch(self.draft, n["spec_updates"], [])
            else:
                reply = ("I could not reach the model that writes my replies just now. Your message is kept; "
                         "carry on, or type /council so the advisors look at it on your next message.")
        self.last_reply = reply
        self.ui.say("\nTriumvirate> " + reply)
        self.ui.data("draft", {"draft": self.draft, "ready": self.ready, "turn": turn})
        self.ui.data("cost", {"conversation_usd": round(self.spent, 4), "turns_with_council": self.turns_with_council,
                              "turns_without_council": self.turns_without_council})
        self._checkpoint()

    # ------------------------------------------------------------------ finalize
    def finalize(self) -> CouncilResult:
        self.ui.status("writing the full specification")
        statements = "\n".join(f"{i}. {s}" for i, s in enumerate(self.statements, start=1)) or "(see draft)"
        draft_json = prompt_json(self.draft)
        context = "ATTACHED FILES:\n" + self._attachment_context()
        spec: AgentSpec | None = None
        error = ""
        raw_text = ""
        try:
            for attempt in range(2):
                if attempt == 0:
                    c = self._call("spec_writer", "finalize_spec", context=context, schema=SPEC_SCHEMA,
                                   statements=statements, draft_spec=draft_json)
                else:
                    c = self._call("spec_writer", "revise_spec", context=context, attempt=attempt,
                                   spec_json=raw_text[:20000], issues=error,
                                   answers="(none - fix the format/validation problem)")
                raw_text = c.text
                try:
                    spec = AgentSpec.from_dict(self._json(c, role="spec_writer"))
                    break
                except (ProtocolError, SpecError) as exc:
                    error = f"The JSON was invalid or incomplete: {exc}"
            if spec is None:
                self.ui.say(f"Could not produce a valid specification ({error}). Try /done again or add detail.")
                return CouncilResult(attachments=self.attachments, conversation_usd=self.spent,
                                     statements=self.statements)
            spec = self._check_and_revise(spec, context)
        except BudgetExceeded as exc:
            self.ui.say(f"\nStopped: {exc}")
            return CouncilResult(attachments=self.attachments, conversation_usd=self.spent, statements=self.statements)
        self._ensure_version_bump(spec)
        self._confirm_tier(spec)
        added = spec.apply_safety_requirements()
        spec_path = self._save(spec)
        result = CouncilResult(spec=spec, attachments=self.attachments, spec_path=spec_path,
                               conversation_usd=self.spent, statements=self.statements)
        self.ui.say("\n" + spec.render_description())
        self.ui.data("spec", {"spec": spec.to_dict(), "added": added, "path": str(spec_path) if spec_path else "",
                              "upgrade_of": str(self.attachments.base.source) if self.attachments.base else ""})
        if added:
            self.ui.say(f"\n(Safety requirements added by the workflow standard: {', '.join(added)})")
        if self.attachments.base is not None:
            self.ui.say(f"\nThis will be built as an improved version of: {self.attachments.base.source}\n"
                        "Your existing folder is not modified; the new version is saved separately.")
        est = estimate_build(spec, self.cfg, self.router.prices)
        result.estimate = est
        run_budget = float(self.cfg.get("budget", "max_usd_per_run", 15.0))
        self.ui.say("\n" + estimate_report(est, conversation_usd=self.spent, run_budget=run_budget,
                                           tracker=self.router.usage, cfg=self.cfg))
        self.ui.data("estimate", estimate_payload(est, conversation_usd=self.spent, run_budget=run_budget,
                                                  tracker=self.router.usage))
        self.ui.say(f"\nSpecification saved to: {spec_path}")
        if self.preflight is not None:
            approved = bool(self.preflight(est, spec))
        else:
            approved = self.ui.confirm("\nBegin building this agent?")
            threshold = float(self.cfg.get("budget", "confirm_if_estimate_over", 5.0))
            if approved and est.expected_usd > threshold:
                approved = self.ui.confirm(f"The estimate ({usd(est.expected_usd)}) is above your "
                                           f"{usd(threshold)} confirmation threshold. Build anyway?")
        result.approved = approved
        return result

    def _confirm_tier(self, spec: AgentSpec) -> None:
        """The side-effect tier decides which safety requirements apply, so the owner confirms it; the
        owner can raise the tier the models proposed, never lower it."""
        answer = self.ui.ask("\n" + TIER_QUESTION + "\n> ").strip().lower()
        proposed = int(spec.side_effect_tier)
        wanted = proposed
        # A bare "none"/"no" keeps the proposed tier. After a leading "none"/"no", a side effect named
        # after "but", "except" or "however" still counts ("no money, but it places orders"); any other
        # answer is checked in full. Whole words only, so "fundamentals", "repayment" or "postgres" do
        # not raise the tier, and "order" is not counted in the phrase "in order".
        first, _, rest = re.sub(r"[\s,.;:!?-]+", " ", answer).strip().partition(" ")
        checked = answer
        if first in {"none", "no", "n", "nothing"}:
            contrast = re.search(r"\b(?:but|except|however)\b(.*)", answer, re.S)
            checked = contrast.group(1) if contrast else rest
        if re.search(r"\b(?:money|both|orders|ordered|ordering|trad(?:e|es|ed|er|ers|ing)|"
                     r"fund(?:s|ed|ing)?|pay(?:s|ing|ment|ments|out|outs)?|paid|buy(?:s|ing)?|bought|"
                     r"sell(?:s|ing)?|sold)\b|(?<!\bin )\border\b", checked):
            wanted = 2
        elif re.search(r"\b(?:messag(?:e|es|ed|ing)|e-?mail(?:s|ed|ing)?|post(?:s|ed|ing)?|"
                       r"send(?:s|ing)?|sent|yes)\b", checked):
            wanted = max(1, proposed)
        if wanted > proposed:
            spec.side_effect_tier = wanted
            self.statements.append(f"Owner confirmed side-effect tier {wanted} ({answer}).")
            self.ui.say(f"Safety level raised to tier {wanted} based on your answer.")
        elif wanted < proposed:
            self.ui.say(f"Keeping the models' proposed safety level (tier {proposed}); it is never lowered "
                        "automatically.")

    def _ensure_version_bump(self, spec: AgentSpec) -> None:
        """An upgrade must carry a higher version than the agent it improves."""
        base = self.attachments.base
        if not base:
            return
        old = (base.spec or {}).get("version", "1.0.0")
        if version_tuple(spec.version) <= version_tuple(old):
            major, minor = (version_tuple(old) + (0, 0))[:2]
            spec.version = f"{major}.{minor + 1}.0"

    def _check_and_revise(self, spec: AgentSpec, context: str) -> AgentSpec:
        for round_no in range(2):
            spec_json = spec.to_json(compact=True)
            checks = [
                ("spec_checker", "ambiguity, missing or contradictory requirements, and unsafe behaviour"),
                ("feasibility_checker", "testability, feasibility on a Windows PC, running cost, and "
                                        "legal / terms-of-service risk"),
            ]

            def run(check, spec_json=spec_json, round_no=round_no):
                role, focus = check
                try:
                    c = self._call(role, "spec_check", focus=focus, spec_json=spec_json, attempt=round_no)
                    data = self._json(c, role=role)
                    return data if isinstance(data, dict) else {"blocking": [], "minor": []}
                except (ProtocolError, ProviderError, WeeklyLimitExceeded):
                    return {"blocking": [], "minor": []}

            self.ui.status("Gemini and ChatGPT are checking the specification")
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(run, checks))
            blocking = [b for r in results for b in (r.get("blocking") or []) if isinstance(b, dict)]
            minor = [m for r in results for m in (r.get("minor") or [])]
            if not blocking:
                return spec
            self.ui.say("\nBefore this becomes a binding contract, please answer:")
            for i, b in enumerate(blocking[:6], start=1):
                self.ui.say(f"  {i}. {b.get('question')}" + (f"  ({b.get('why')})" if b.get("why") else ""))
            self.ui.data("questions", {"items": [{"question": str(b.get("question", "")), "why": str(b.get("why", ""))}
                                                 for b in blocking[:6]]})
            answers = self.ui.ask("\nYour answers (number them; or type 'skip' to let Triumvirate choose "
                                  "sensible defaults)> ")
            if answers.strip().lower() == "/quit":
                return spec
            self.statements.append(f"Answers to contract questions: {answers}")
            issues = prompt_json({"blocking": blocking[:6], "minor": minor[:8]})
            c = self._call("spec_writer", "revise_spec", context=context, spec_json=spec.to_json(compact=True),
                           issues=issues, answers=answers, attempt=round_no + 10)
            try:
                spec = AgentSpec.from_dict(self._json(c, role="spec_writer"))
            except (ProtocolError, SpecError) as exc:
                self.ui.say(f"(Revision could not be applied: {exc}; keeping the previous version.)")
                return spec
        return spec

    def _save(self, spec: AgentSpec) -> Path | None:
        if not self.specs_dir:
            return None
        self.specs_dir.mkdir(parents=True, exist_ok=True)
        path = self.specs_dir / f"{spec.package}-{datetime.now():%Y%m%d-%H%M%S}.json"
        data = {"spec": spec.to_dict(), "attachments": self.attachments.to_state(),
                "statements": self.statements}
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        return path


def estimate_payload(est, *, conversation_usd: float, run_budget: float, tracker) -> dict:
    """The estimate as plain data for a graphical front end (mirrors report.estimate_report)."""
    from triumvirate.estimate import STAGE_LABELS

    spent = tracker.week_spend() if tracker is not None else {}
    lines = [{"stage": STAGE_LABELS.get(ln.stage, ln.stage), "role": ln.role, "model": ln.model,
              "usd": round(ln.usd, 4)} for ln in est.expected]
    weekly = []
    for model, planned in sorted(est.by_model().items()):
        limit = tracker.limits.get(model) if tracker is not None else None
        weekly.append({"model": model, "spent": round(spent.get(model, 0.0), 4), "planned": round(planned, 4),
                       "limit": limit})
    return {"expected": round(est.expected_usd, 4), "low": round(est.low_usd, 4), "high": round(est.high_usd, 4),
            "conversation": round(conversation_usd, 4), "total_expected": round(est.expected_usd + conversation_usd, 4),
            "run_budget": run_budget, "files": est.files, "lines": lines, "weekly": weekly}
