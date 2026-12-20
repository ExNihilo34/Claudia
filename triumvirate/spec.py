"""AgentSpec: the approved contract for a new agent."""

from __future__ import annotations

import json
import keyword
import math
import re
import textwrap
from dataclasses import asdict, dataclass, field
from typing import Any

from triumvirate.config import ConfigError, normalise_provider_mode

METADATA_MAX_KEYS = 50
METADATA_MAX_CHARS = 2000

TIER_NAMES = {
    0: "Tier 0 - read-only / advisory (no external actions)",
    1: "Tier 1 - reversible external actions (messages, posts, file edits)",
    2: "Tier 2 - spends money or takes hard-to-reverse actions",
}


class SpecError(Exception):
    pass


@dataclass
class Requirement:
    id: str
    text: str
    verification: str = "test"  # test | eval | inspection | operational


@dataclass
class Credential:
    name: str
    purpose: str = ""
    kind: str = "api_key"   # api_key | webhook | oauth | connector | other
    where_to_get: str = ""
    required: bool = True


@dataclass
class AgentSpec:
    name: str
    package: str
    summary: str
    purpose: str = ""
    users: str = ""
    exclusions: list[str] = field(default_factory=list)
    functions: list[str] = field(default_factory=list)
    capabilities: list[str] = field(default_factory=list)
    interface: dict[str, Any] = field(default_factory=dict)
    requirements: list[Requirement] = field(default_factory=list)
    targets: dict[str, str] = field(default_factory=dict)
    side_effect_tier: int = 0
    permissions: list[str] = field(default_factory=list)
    prohibited_actions: list[str] = field(default_factory=list)
    approvals: list[str] = field(default_factory=list)
    credentials: list[Credential] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    data_handling: list[str] = field(default_factory=list)
    failure_handling: list[str] = field(default_factory=list)
    backtest: dict[str, Any] = field(default_factory=dict)
    conditions_of_use: list[str] = field(default_factory=list)
    runtime: str = "Python 3.11+ on Windows 10/11"
    version: str = "1.0.0"
    metadata: dict[str, Any] = field(default_factory=dict)   # str / number / bool values only

    # ------------------------------------------------------------------ build
    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "AgentSpec":
        if not isinstance(d, dict):
            raise SpecError("Specification must be a JSON object")
        name = clean_name(str(d.get("name") or "").strip())
        if not name:
            raise SpecError("Specification needs a name")
        package = str(d.get("package") or "").strip() or to_package(name)
        package = to_package(package)
        reqs = []
        for i, r in enumerate(d.get("requirements") or [], start=1):
            if isinstance(r, str):
                reqs.append(Requirement(id=f"R{i}", text=r))
            elif isinstance(r, dict) and r.get("text"):
                reqs.append(Requirement(id=str(r.get("id") or f"R{i}"), text=str(r["text"]),
                                        verification=str(r.get("verification") or "test")))
        creds = []
        for c in d.get("credentials") or []:
            if isinstance(c, str):
                creds.append(Credential(name=c))
            elif isinstance(c, dict) and c.get("name"):
                creds.append(Credential(name=str(c["name"]), purpose=str(c.get("purpose", "")),
                                        kind=str(c.get("kind", "api_key")),
                                        where_to_get=str(c.get("where_to_get", "")),
                                        required=bool(c.get("required", True))))
        try:
            tier = int(d.get("side_effect_tier", 0))
        except (TypeError, ValueError):
            tier = 0
        spec = cls(
            name=name, package=package, summary=str(d.get("summary") or d.get("purpose") or "").strip(),
            purpose=str(d.get("purpose") or ""), users=str(d.get("users") or ""),
            exclusions=_strs(d.get("exclusions")), functions=_strs(d.get("functions")),
            capabilities=_strs(d.get("capabilities")),
            interface=d.get("interface") if isinstance(d.get("interface"), dict) else {},
            requirements=reqs, targets={str(k): str(v) for k, v in (d.get("targets") or {}).items()},
            side_effect_tier=max(0, min(2, tier)), permissions=_strs(d.get("permissions")),
            prohibited_actions=_strs(d.get("prohibited_actions")), approvals=_strs(d.get("approvals")),
            credentials=creds, dependencies=_strs(d.get("dependencies")),
            data_handling=_strs(d.get("data_handling")), failure_handling=_strs(d.get("failure_handling")),
            backtest=d.get("backtest") if isinstance(d.get("backtest"), dict) else {},
            conditions_of_use=_strs(d.get("conditions_of_use")),
            runtime=str(d.get("runtime") or "Python 3.11+ on Windows 10/11"),
            version=str(d.get("version") or "1.0.0"),
            metadata=_metadata(d.get("metadata")),
        )
        spec.validate()
        return spec

    def validate(self) -> None:
        problems = []
        if not self.summary:
            problems.append("summary is empty")
        if not self.requirements:
            problems.append("no requirements")
        ids = [r.id for r in self.requirements]
        if len(ids) != len(set(ids)):
            problems.append("requirement ids are not unique")
        if not self.package.isidentifier() or keyword.iskeyword(self.package):
            problems.append(f"package '{self.package}' is not a valid Python package name")
        if problems:
            raise SpecError("; ".join(problems))

    def apply_safety_requirements(self) -> list[str]:
        """Add the release controls the workflow standard requires for this tier."""
        added: list[str] = []
        existing = " ".join(r.text.lower() for r in self.requirements)

        def add(rid: str, text: str, verification: str = "test") -> None:
            if rid not in {r.id for r in self.requirements}:
                self.requirements.append(Requirement(rid, text, verification))
                added.append(rid)

        add("R-SAFE-1", "No API key, token, or secret is hard-coded; all are read from environment "
                        "variables or a .env file, and none is written to logs or output.", "inspection")
        add("R-SAFE-2", "Every external network call has a timeout and a bounded number of retries, and "
                        "failures produce a clear error message instead of a crash.", "inspection")
        if self.side_effect_tier >= 1:
            if "dry-run" not in existing and "dry run" not in existing:
                add("R-SAFE-3", "A --dry-run option (and DRY_RUN=1 environment variable) logs every intended "
                                "external action without performing it.")
            add("R-SAFE-4", "Per-run and per-day action limits are enforced in code, outside the model's "
                            "control, and the agent stops when a limit is reached.")
        if self.side_effect_tier >= 2:
            add("R-SAFE-5", "Hard spending/position limits are enforced in code and actions above a "
                            "configured threshold require explicit human approval.")
            add("R-SAFE-6", "A kill switch (a STOP file in the agent folder or a configured command) halts all "
                            "new actions immediately.")
            add("R-SAFE-7", "External actions use idempotency keys or de-duplication, and an action with an "
                            "uncertain outcome is reconciled before any retry.", "inspection")
        if self.backtest.get("enabled"):
            add("R-BT-1", f"A backtest command (`{self.backtest_command()}`) replays historical or recorded "
                          "data and writes backtest_report.json with the metrics named in the contract.")
        return added

    def backtest_command(self) -> str:
        return str(self.backtest.get("command") or f"python -m {self.package}.backtest")

    def provider_mode(self) -> str | None:
        """The provider mode recorded in the spec's metadata, or None when the spec names none."""
        value = self.metadata.get("provider_mode") if isinstance(self.metadata, dict) else None
        if value is None or not str(value).strip():
            return None
        try:
            return normalise_provider_mode(value)
        except ConfigError as exc:
            raise SpecError(str(exc)) from exc

    # ------------------------------------------------------------------ output
    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_json(self, *, compact: bool = False) -> str:
        data = self.to_dict()
        if compact:
            data = {k: v for k, v in data.items() if v not in ("", [], {}, None)}
            return json.dumps(data, separators=(",", ":"), ensure_ascii=False)
        return json.dumps(data, indent=2, ensure_ascii=False)

    def credential_names(self) -> list[str]:
        return [c.name for c in self.credentials]

    def render_description(self, width: int = 88) -> str:
        w = lambda s, ind="    ": textwrap.fill(s, width=width, initial_indent=ind,  # noqa: E731
                                                  subsequent_indent=ind + "  ")
        out = [f"{'=' * width}", f"  PROPOSED AGENT: {self.name}  (package: {self.package}, v{self.version})",
               f"{'=' * width}", "", "SUMMARY", w(self.summary)]
        if self.purpose and self.purpose != self.summary:
            out += ["", "PURPOSE", w(self.purpose)]
        if self.users:
            out += ["", "INTENDED USERS", w(self.users)]

        def section(title: str, items: list[str]) -> None:
            if items:
                out.extend(["", title])
                out.extend(w(f"- {x}") for x in items)

        section("FUNCTIONS (what it does)", self.functions)
        section("CAPABILITIES", self.capabilities)
        out += ["", "SPECIFICATIONS", w(f"- Runtime: {self.runtime}")]
        for item in self.interface.get("public_api", []) or []:
            if isinstance(item, dict):
                out.append(w(f"- API: {item.get('signature', '')} - {item.get('behavior', '')}"))
        for item in self.interface.get("cli", []) or []:
            if isinstance(item, dict):
                out.append(w(f"- Command: {item.get('command', '')} - {item.get('behavior', '')}"))
        for dep in self.dependencies:
            out.append(w(f"- Dependency: {dep}"))
        for k, v in self.targets.items():
            out.append(w(f"- Target ({k}): {v}"))
        out += ["", "REQUIREMENTS (each is verified before release)"]
        out.extend(w(f"{r.id}: {r.text}  [{r.verification}]") for r in self.requirements)
        if self.backtest.get("enabled"):
            out += ["", "BACKTESTING", w(str(self.backtest.get("description", ""))),
                    w(f"- Command: {self.backtest_command()}")]
            for k, v in (self.backtest.get("metrics") or {}).items():
                out.append(w(f"- Must achieve {k} {v}"))
        out += ["", "CONDITIONS OF USE", w(f"- {TIER_NAMES.get(self.side_effect_tier, '')}")]
        for x in self.conditions_of_use:
            out.append(w(f"- {x}"))
        section("PERMISSIONS", self.permissions)
        section("PROHIBITED ACTIONS", self.prohibited_actions)
        section("HUMAN APPROVAL REQUIRED FOR", self.approvals)
        section("DATA HANDLING", self.data_handling)
        section("FAILURE HANDLING", self.failure_handling)
        section("EXCLUSIONS (out of scope)", self.exclusions)
        if self.credentials:
            out += ["", "KEYS, WEBHOOKS AND CONNECTORS YOU WILL NEED"]
            for c in self.credentials:
                need = "required" if c.required else "optional"
                out.append(w(f"- {c.name} ({c.kind}, {need}): {c.purpose} {('Get it: ' + c.where_to_get) if c.where_to_get else ''}".rstrip()))
        else:
            out += ["", "KEYS, WEBHOOKS AND CONNECTORS YOU WILL NEED", w("- None")]
        return "\n".join(out)

    def to_contract_md(self) -> str:
        lines = [f"# Contract: {self.name} v{self.version}", "", f"**Summary:** {self.summary}", ""]
        if self.purpose:
            lines += [f"**Purpose:** {self.purpose}", ""]
        lines += [f"**Side-effect tier:** {TIER_NAMES.get(self.side_effect_tier)}", "", "## Requirements", ""]
        lines += [f"- **{r.id}** ({r.verification}): {r.text}" for r in self.requirements]
        lines += ["", "## Interface", "", "```json", json.dumps(self.interface, indent=2), "```", ""]
        for title, items in [("Functions", self.functions), ("Capabilities", self.capabilities),
                             ("Permissions", self.permissions), ("Prohibited actions", self.prohibited_actions),
                             ("Approvals", self.approvals), ("Data handling", self.data_handling),
                             ("Failure handling", self.failure_handling), ("Exclusions", self.exclusions),
                             ("Conditions of use", self.conditions_of_use)]:
            if items:
                lines += [f"## {title}", ""] + [f"- {x}" for x in items] + [""]
        if self.targets:
            lines += ["## Targets", ""] + [f"- {k}: {v}" for k, v in self.targets.items()] + [""]
        if self.credentials:
            lines += ["## Credentials", ""] + [f"- `{c.name}` ({c.kind}): {c.purpose}" for c in self.credentials] + [""]
        if self.backtest.get("enabled"):
            lines += ["## Backtest", "", str(self.backtest.get("description", "")), "",
                      f"Command: `{self.backtest_command()}`", ""]
            lines += [f"- {k} {v}" for k, v in (self.backtest.get("metrics") or {}).items()] + [""]
        return "\n".join(lines)


def _strs(value: Any) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        return [value]
    return [str(x) if not isinstance(x, dict) else json.dumps(x, ensure_ascii=False) for x in value]


def _metadata(value: Any) -> dict[str, Any]:
    """Keep spec metadata to plain str / number / bool values; anything else becomes short JSON text.
    A provider_mode that is not a known mode is refused (never silently replaced)."""
    if not isinstance(value, dict):
        return {}
    out: dict[str, Any] = {}
    for k, v in value.items():
        if len(out) >= METADATA_MAX_KEYS:
            break
        key = str(k).strip()[:80]
        if not key or v is None:
            continue
        if isinstance(v, bool):
            out[key] = v
        elif isinstance(v, int):
            out[key] = v
        elif isinstance(v, float):
            if math.isfinite(v):
                out[key] = v
        elif isinstance(v, str):
            out[key] = v[:METADATA_MAX_CHARS]
        else:
            out[key] = json.dumps(v, ensure_ascii=False, default=str)[:METADATA_MAX_CHARS]
    mode = out.get("provider_mode")
    if mode is not None:
        if not isinstance(mode, str) or not mode.strip():
            out.pop("provider_mode")
        else:
            try:
                out["provider_mode"] = normalise_provider_mode(mode)
            except ConfigError as exc:
                raise SpecError(f"metadata.provider_mode: {exc}") from exc
    return out


def clean_name(name: str) -> str:
    name = re.sub(r"[^A-Za-z0-9 _-]", "", name).strip()
    return re.sub(r"\s+", " ", name)[:60]


def to_package(name: str) -> str:
    s = re.sub(r"[^0-9a-zA-Z]+", "_", name).strip("_").lower()
    s = re.sub(r"_+", "_", s)
    if not s:
        s = "agent"
    if s[0].isdigit():
        s = "agent_" + s
    if keyword.iskeyword(s):
        s += "_agent"
    return s


def folder_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_") or "Agent"
