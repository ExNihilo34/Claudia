"""Role-based model router: picks the model, enforces budgets, caches, records spend.

Every model call in Triumvirate goes through Router.call. In order it:
  1. renders the prompt and checks it does not contain one of your own API keys (redacts and records if it does);
  2. returns a cached answer for an identical call in the same run (free; happens on resume);
  3. checks the per-run budget and the model's weekly cap against a projected cost;
  4. calls the vendor; if the answer was cut off at the output cap (or came back empty), retries once with a
     larger cap and a lower effort, then reports the cut-off plainly instead of "could not be understood";
  5. records tokens, cost and whether the answer was truncated in the ledger and the weekly usage file.

`json_from` (v1.2) turns a model answer into JSON and, when the answer is not valid JSON, asks the cheap
json_repairer role to re-emit it as JSON before the caller repeats the expensive call.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path

from triumvirate.config import ANTHROPIC_ONLY, Config, model_vendor
from triumvirate.ledger import Ledger
from triumvirate.pricing import PriceBook, estimate_tokens
from triumvirate.prompts import PromptLibrary
from triumvirate.protocol import ProtocolError, extract_json
from triumvirate.providers.base import Completion, Message, Provider, ProviderError, Usage
from triumvirate.usage import Budget, BudgetExceeded, UsageRecord, UsageTracker, WeeklyLimitExceeded

EFFORT_LADDER = ["minimal", "low", "medium", "high"]
UTILITY_ROLES = {"turn_triager", "json_repairer"}   # mechanical jobs: never receive the owner's resume note
KEY_ENV_NAMES = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY")
_KEY_SHAPES = re.compile(r"\b(sk-ant-[A-Za-z0-9_\-]{20,}|sk-(?:proj-)?[A-Za-z0-9_\-]{20,}|AIza[0-9A-Za-z_\-]{30,}"
                         # a Discord bot token: the user id in base64 (M, N or O, then D, T, j or z, then only letters
                         # and digits), a timestamp and a signature, separated by dots, with a digit in it
                         r"|[MNO][DTjz](?=[A-Za-z0-9_\-.]{0,100}\d)[A-Za-z0-9]{21,26}\.[A-Za-z0-9_\-]{6,7}\."
                         r"[A-Za-z0-9_\-]{27,})")
# The wider shapes the attachment reader uses (Slack/GitHub tokens, Discord/Slack webhooks, private-key blocks
# such as the one in a Google service-account JSON), plus *literal*-only forms of the generic "token = ..."
# shape: a quoted string (also as a JSON, TOML or Python-dict entry, "api_key": "..."), a whole NAME=value line
# as in a .env file, or a whole `name: value` or `name = value` line as in a YAML, INI or .cfg file. An identifier
# on the right-hand side of code (self.token = settings.token_value) is not a secret, and is left alone so a code
# excerpt is never corrupted on its way to a model.
_WIDE_SHAPES = [
    re.compile(r"xox[abprs]-[A-Za-z0-9\-]{10,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/\S+"),
    re.compile(r"https://hooks\.slack\.com/services/\S+"),
    # Only key-body characters may sit between the markers (base64, line breaks, the \n escapes of a JSON
    # string, the Proc-Type/DEK-Info lines of an encrypted key), so a BEGIN marker kept as a constant in one
    # file never swallows the code up to an END marker in a later file of the same message. The body stops at
    # another BEGIN marker, so a text full of BEGIN markers without an END is searched quickly.
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----(?:\\[rn]|[A-Za-z0-9+/=\s:,]|-(?!----BEGIN)){0,20000}?"
               r"-----END [A-Z ]*PRIVATE KEY-----"),
]
_SECRET_WORDS = r"(?:api[_-]?key|secret|token|password|passwd|bearer)"
# The name may carry a prefix (broker_api_key) and is followed by an optional closing quote or bracket, and in
# Python or TypeScript by a type, so `"token": "..."`, `config["api_key"] = "..."`, `api_key = "..."` and
# `API_KEY: str = "..."` all match. The name's other parts are capped at 100 characters so a long run of word
# characters cannot make the search slow. A quoted value that starts with "." is a module path (a lazy-import
# map's "Name": ".module"), not a key.
_TYPED_OR_PLAIN_SEPARATOR = r"(?:[ \t]*:[ \t]*[A-Za-z_][\w.\[\]| ]{0,60}?[ \t]*=|\s*[=:])"
_LITERAL_SECRET = re.compile(
    r"(?i)(" + _SECRET_WORDS + r"[\w-]{0,100}['\"]?\]?" + _TYPED_OR_PLAIN_SEPARATOR + r"\s*)(['\"])(?!\.)"
    r"([A-Za-z0-9_\-\./+=]{16,})\2")
_ENV_LINE_SECRET = re.compile(
    r"(?m)^([ \t]*[A-Z][A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD)[A-Z0-9_]*[ \t]*=[ \t]*)([^\s'\"#]{16,})"
    r"[ \t]*(?=\r?$)")
# A value without quotes counts only when it mixes letters and digits (a digit, letters, a digit again), as
# generated keys do. Otherwise it is a name in code - a dict's last entry ("max_tokens": settings.max_output_tokens),
# a typed field (token_provider: TokenProviderProtocol), JavaScript's token: process.env.DISCORD_TOKEN, a constant
# such as _IMDSV2_SESSION_TOKEN_TTL - and is left alone.
_KEYLIKE_BARE_VALUE = r"(?!\.)(?=[A-Za-z0-9_\-./+=]{0,100}?\d[A-Za-z]{1,40}\d)"
_YAML_LINE_SECRET = re.compile(
    r"(?im)^([ \t]*(?:-[ \t]+)?['\"]?[\w-]{0,100}" + _SECRET_WORDS + r"[\w-]{0,100}['\"]?[ \t]*[:=][ \t]*)"
    + _KEYLIKE_BARE_VALUE + r"([A-Za-z0-9_\-./+=]{16,})([ \t]*(?:#[^\r\n]*)?)(?=\r?$)")


_NOTHING = object()


class OutputCutOff(ProtocolError):
    """A model's answer was cut off at its output cap even after one retry."""


_SECRET_ENV_NAME = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|WEBHOOK)", re.I)

# Vendors an anthropic_only run may reach (the Claude Code plan seat is registered as "anthropic").
ANTHROPIC_ONLY_VENDORS = {"anthropic", "claude_code"}
try:
    _USAGE_FIELDS = {f.name for f in dataclasses.fields(UsageRecord)}
except TypeError:
    _USAGE_FIELDS = set()


def redact_keys(text: str) -> tuple[str, int]:
    """Replace literal values of the configured API keys, anything shaped like a vendor key, the wider token
    and webhook shapes, and literal `password = "..."` / `"api_key": "..."` / `API_KEY: str = "..."` /
    `API_KEY=...` / `api_key: ...` / `api_key = ...` values with [REDACTED], in every message that leaves this
    PC. Identifiers (settings.token_value) are left alone so code excerpts stay intact. Best effort: a short
    password, one with symbols, or a key in an unusual format can still get through."""
    n = 0
    for name in KEY_ENV_NAMES:
        val = os.environ.get(name, "")
        if val and len(val) >= 12 and val in text:
            text = text.replace(val, "[REDACTED]")
            n += 1
    # v1.3.0 (inside Claudia): every secret-looking setting in this program's environment is scrubbed too
    # (Discord token, webhooks...), since the builder now shares one keys file with Claudia.
    for name, val in list(os.environ.items()):
        if name in KEY_ENV_NAMES or not _SECRET_ENV_NAME.search(name):
            continue
        if val and len(val) >= 12 and val in text:
            text = text.replace(val, "[REDACTED]")
            n += 1
    text, m = _KEY_SHAPES.subn("[REDACTED]", text)
    for pat in _WIDE_SHAPES:
        text, k = pat.subn("[REDACTED]", text)
        m += k
    text, k = _LITERAL_SECRET.subn(lambda mt: mt.group(1) + mt.group(2) + "[REDACTED]" + mt.group(2), text)
    m += k
    text, k = _ENV_LINE_SECRET.subn(lambda mt: mt.group(1) + "[REDACTED]", text)
    m += k
    text, k = _YAML_LINE_SECRET.subn(lambda mt: mt.group(1) + "[REDACTED]" + mt.group(3), text)
    m += k
    return text, n + m


class Router:
    def __init__(self, cfg: Config, providers: dict[str, Provider], *, usage: UsageTracker,
                 prices: PriceBook, prompts: PromptLibrary, budget: Budget | None = None,
                 ledger: Ledger | None = None, cache_dir: Path | None = None,
                 run_id: str = "", mock: bool = False):
        self.cfg = cfg
        self.providers = providers
        self.usage = usage
        self.prices = prices
        self.prompts = prompts
        self.budget = budget
        self.ledger = ledger
        self.cache_dir = cache_dir
        self.run_id = run_id
        self.mock = mock
        self.human_note = ""  # guidance supplied on resume, appended to every prompt
        self.last_cache_key = ""
        self.output_ceiling = int(cfg.get("limits", "max_output_tokens_ceiling", 64000))

    def model_for(self, role: str, escalate: bool = False) -> str:
        rc = self.cfg.role(role)
        return rc.escalation_model if (escalate and rc.escalation_model) else rc.model

    def call(self, role: str, template: str, *, context: str = "", history: list[Message] | None = None,
             stage: str = "", attempt: int = 0, escalate: bool = False,
             max_output_tokens: int | None = None, **variables: object) -> Completion:
        rc = self.cfg.role(role)
        model = self.model_for(role, escalate)
        self._check_mode(stage, role, rc.provider, model)
        max_out = max_output_tokens or rc.max_output_tokens
        rendered = self.prompts.render(template, **variables)
        prompt = rendered.user
        if self.human_note and role not in UTILITY_ROLES:
            prompt += f"\n\nGUIDANCE FROM THE HUMAN OWNER (follow it):\n{self.human_note}"
        history = [Message(m.role, m.content) for m in history] if history else None

        # Never send one of your own keys to a vendor, whatever file or test output it came from.
        system, context, prompt, leaked = self._scrub(rendered.system, context, prompt, history)
        hist_text = json.dumps([(m.role, m.content) for m in history or []], ensure_ascii=False)
        if leaked:
            self._event(stage, "key_redacted", role=role, count=leaked)

        key = self._cache_key(stage, role, attempt, rc.provider, model, rc.effort, max_out,
                              rendered.version, system, context, prompt, hist_text)
        self.last_cache_key = key
        cached = self._cache_get(key)
        if cached is not None:
            return cached

        provider = self.providers[rc.provider]
        effort = rc.effort
        cap = max_out
        for retry in range(2):
            in_tokens = estimate_tokens(system + context + prompt + hist_text)
            # Reserve the full allowed output and the more expensive input/cache-write rate.
            # Input token counts remain estimates; this is not a vendor billing guarantee.
            # A plan-billed provider (Claude Code) costs nothing per token: reserve and record $0.
            on_plan = getattr(provider, "billing", "") == "subscription"
            projected = 0.0 if on_plan else self.prices.projected(model, in_tokens, cap)
            if self.budget:
                self.budget.check(projected)          # reserves the projection until settled below
            try:
                self.usage.check(model, projected)    # reserves the weekly projection
            except Exception:
                if self.budget:
                    self.budget.add(0.0, reserved_usd=projected)
                raise
            try:
                completion = provider.complete(
                    model=model, system=system, context=context, prompt=prompt, history=history,
                    max_output_tokens=cap, effort=effort,
                    cache_key=f"tv-{self.run_id}-{role}" if self.run_id else None,
                )
            except Exception:
                if self.budget:
                    self.budget.add(0.0, reserved_usd=projected)
                self.usage.release(model, projected)
                raise
            completion.cost_usd = self.prices.cost(model, completion.usage)
            if on_plan or completion.meta.get("billing") == "subscription":
                completion.meta["api_equivalent_usd"] = round(completion.cost_usd, 6)
                completion.cost_usd = 0.0
            completion.meta.update({"role": role, "prompt": rendered.name, "prompt_version": rendered.version,
                                    "cache_key": key, "max_output_tokens": cap, "effort": effort,
                                    "provider": rc.provider, "provider_mode": self.provider_mode})
            self._record(stage, role, rc.provider, model, completion.usage, completion.cost_usd,
                         truncated=completion.truncated or not completion.text.strip(), reserved=projected)
            if completion.truncated or not completion.text.strip():
                self._event(stage, "output_cut_off", role=role, model=model, max_output_tokens=cap,
                            output_tokens=completion.usage.output_tokens, retry=retry)
                if retry == 0:
                    cap = min(self.output_ceiling, max(cap * 2, 2000))
                    if effort in EFFORT_LADDER and EFFORT_LADDER.index(effort) > 0:
                        effort = EFFORT_LADDER[EFFORT_LADDER.index(effort) - 1]
                    continue
                raise OutputCutOff(
                    f"The {role} model ({model}) ran out of room: its answer was cut off at the output limit "
                    f"({cap:,} tokens, including the model's reasoning) even after one retry with a larger limit. "
                    f"Raise [roles.{role}] max_output_tokens in config/triumvirate.toml, lower its effort, or split the "
                    "work (fewer files per batch, a smaller agent). The partial answer, if any, is in the run folder.")
            self._cache_put(key, completion)
            return completion
        raise AssertionError("unreachable")

    def json_from(self, completion: Completion, *, stage: str = "", role: str = "", attempt: int = 0, valid=None,
                  on_cost=None):
        """The JSON in a model answer. When it cannot be parsed - or `valid(value)` says the parsed value is not
        the shape the caller needs (a stray `{}` found inside prose, say) - and a json_repairer role is
        configured, one cheap repair call re-emits the whole answer as valid JSON (recorded as a `json_repaired`
        event). Only if that also fails is ProtocolError raised, and the caller may repeat the expensive call.

        Guarantees (independent review of v1.2.0, findings B1/M1/m6):
          * `last_cache_key` always names the EXPENSIVE call afterwards, so an escalation forgets the right
            answer and a resume re-asks the right model;
          * a successful repair is cached under the expensive call's key, so a resume replays valid JSON
            instead of paying for the repair again;
          * a repairer that is busy, over its weekly cap or cut off counts as "repair failed" (ProtocolError),
            never as a new kind of failure: every caller keeps its v1.1 re-ask behaviour;
          * a repair may not invent content: on the wrong-shape path every top-level key of the repaired object
            must occur literally in the original answer, and a repair marked "truncated" is a failure."""
        primary_key = str(completion.meta.get("cache_key") or self.last_cache_key or "")
        value = _NOTHING
        try:
            value = extract_json(completion.text)
            if valid is None or valid(value):
                return value
        except ProtocolError:
            pass
        if not self.cfg.has_role("json_repairer") or not completion.text.strip():
            if value is _NOTHING:
                raise ProtocolError("No valid JSON found in model output")
            raise ProtocolError("The model's JSON did not have the expected shape")
        self._event(stage, "json_repair", role=role, chars=len(completion.text))
        try:
            try:
                repaired = self.call("json_repairer", "json_repair", stage=stage, attempt=attempt,
                                     broken=completion.text[:120000])
            except BudgetExceeded:
                raise
            except (ProviderError, WeeklyLimitExceeded, OutputCutOff) as exc:
                self._event(stage, "json_repair_failed", role=role, reason=f"{type(exc).__name__}: {exc}"[:300])
                raise ProtocolError(f"No valid JSON found in model output (the repair could not run: "
                                    f"{type(exc).__name__})") from exc
            if on_cost is not None:
                on_cost(repaired.cost_usd)
            try:
                fixed = extract_json(repaired.text)
            except ProtocolError:
                self._event(stage, "json_repair_failed", role=role)
                raise
            if isinstance(fixed, dict) and fixed.get("truncated") is True:
                self._event(stage, "json_repair_failed", role=role, reason="truncated")
                raise ProtocolError("The model's answer was incomplete (the repair found it cut off)")
            meaningful = fixed if not isinstance(fixed, dict) else {k: v for k, v in fixed.items() if k != "truncated"}
            invented = (value is not _NOTHING and isinstance(fixed, dict)
                        and any(not re.search(r"\b" + re.escape(str(k)) + r"\b", completion.text) for k in meaningful))
            if not meaningful or invented or (valid is not None and not valid(fixed)):
                # nothing usable: the original answer carried no JSON content of the right shape, so ask again
                self._event(stage, "json_repair_failed", role=role,
                            reason="invented keys" if invented else "empty or wrong shape")
                raise ProtocolError("No valid JSON of the expected shape found in model output (the repair did "
                                    "not produce one either)")
            self._event(stage, "json_repaired", role=role)
            if primary_key and self.cache_dir:
                # a resume replays the repaired text for free instead of repairing the broken answer again
                self._cache_put(primary_key, Completion(text=repaired.text, usage=Usage(), model=completion.model,
                                                         meta={**completion.meta, "repaired": True}))
            return fixed
        finally:
            if primary_key:
                self.last_cache_key = primary_key

    def forget(self, cache_key: str) -> None:
        """Drop a cached answer so a plain resume asks the model again instead of replaying a failure."""
        if self.cache_dir and cache_key:
            f = self.cache_dir / f"{cache_key}.json"
            if f.exists():
                f.unlink()

    def event(self, stage: str, kind: str, **data) -> None:
        """Record a non-call event in the run ledger (advisors skipped, repairs, ...), if there is a ledger."""
        self._event(stage, kind, **data)

    @property
    def provider_mode(self) -> str:
        """The run's provider mode ('' when the settings were loaded without one)."""
        return str(getattr(self.cfg, "provider_mode", "") or "")

    # ------------------------------------------------------------------ internals
    def _check_mode(self, stage: str, role: str, provider: str, model: str) -> None:
        """Defence in depth: an anthropic_only run never reaches a non-Claude model, whatever the routing says.
        Raised before the cache, the budget or any vendor is touched."""
        if self.provider_mode != ANTHROPIC_ONLY:
            return
        vendor = model_vendor(model)
        if provider in ANTHROPIC_ONLY_VENDORS and vendor in ("", "anthropic"):
            return
        self._event(stage, "provider_blocked", role=role, provider=provider, model=model,
                    provider_mode=self.provider_mode)
        raise ProviderError(
            f"Refused: the {role} role would call {provider} model '{model}', but this build runs in "
            "anthropic_only mode, which uses Anthropic Claude models only. Fix [profiles.anthropic_only] in "
            "triumvirate.toml; the mode is never switched automatically.")

    def _scrub(self, system: str, context: str, prompt: str, history: list[Message] | None) -> tuple[str, str, str, int]:
        total = 0
        system, n = redact_keys(system)
        total += n
        context, n = redact_keys(context)
        total += n
        prompt, n = redact_keys(prompt)
        total += n
        for m in history or []:
            m.content, n = redact_keys(m.content)
            total += n
        return system, context, prompt, total

    def _event(self, stage: str, kind: str, **data) -> None:
        if self.ledger:
            self.ledger.event(stage, kind, **data)

    def _record(self, stage: str, role: str, provider: str, model: str, usage: Usage, cost: float, *,
                truncated: bool = False, reserved: float = 0.0) -> None:
        fields: dict = dict(ts=datetime.now().isoformat(timespec="seconds"), run_id=self.run_id,
                            stage=stage, role=role, provider=provider, model=model, usage=usage,
                            cost_usd=cost, mock=self.mock, truncated=truncated)
        if "provider_mode" in _USAGE_FIELDS:
            fields["provider_mode"] = self.provider_mode
        rec = UsageRecord(**fields)
        self.usage.record(rec)
        self.usage.release(model, reserved)
        if self.ledger:
            self.ledger.record_call(rec)
            if "provider_mode" not in _USAGE_FIELDS:
                # the usage record has no mode field: attribute the call in the run ledger beside it
                self.ledger.event(stage, "call_attribution", role=role, provider=provider, model=model,
                                  provider_mode=self.provider_mode, cost_usd=round(cost, 6))
        if self.budget:
            self.budget.add(cost, reserved_usd=reserved)

    def _cache_key(self, *parts: object) -> str:
        h = hashlib.sha256()
        h.update(self.run_id.encode())
        for p in parts:
            h.update(b"\x00")
            h.update(str(p).encode("utf-8", "replace"))
        return h.hexdigest()[:32]

    def _cache_get(self, key: str) -> Completion | None:
        if not self.cache_dir:
            return None
        f = self.cache_dir / f"{key}.json"
        if not f.exists():
            return None
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None
        if not str(d.get("text", "")).strip() or d.get("truncated"):
            return None
        return Completion(text=d["text"], usage=Usage(), model=d["model"], truncated=False,
                          cost_usd=0.0, cached_response=True, meta=d.get("meta", {}))

    def _cache_put(self, key: str, c: Completion) -> None:
        if not self.cache_dir or c.truncated or not c.text.strip():
            return
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        (self.cache_dir / f"{key}.json").write_text(
            json.dumps({"text": c.text, "model": c.model, "truncated": c.truncated, "meta": c.meta}),
            encoding="utf-8")
