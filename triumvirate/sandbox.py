"""Runs generated code: dependency install, compile checks, pytest, backtest commands.

What the sandbox does and does not protect (the honest version):
  * Only a short allow-list of system environment variables reaches a child process, and any of
    those whose name looks like a secret is dropped too. Your API keys are therefore not in the
    environment of generated code or its tests.
  * A comment-only `.env` file is placed in the workspace root so that the usual "load .env"
    helpers (python-dotenv and hand-written loaders), which search parent folders, stop there
    instead of reaching the real `.env`. Run folders are also kept outside the Triumvirate folder.
  * Each project gets its own clean virtual environment (no system packages) with its
    requirements and pytest installed, the same environment its own setup_and_test.bat builds
    later - also when it lists no requirements, so a package it forgot to list fails here.
  * Every command has a timeout, and on timeout the whole process tree is terminated.
  * Optional network refusal: when enabled, a `sitecustomize` module refuses non-loopback
    connections from tests and backtests (or logs them in audit mode).

Generated code still runs as you, on your PC, with access to your files and network. These
measures stop the common accidents; they are not an operating-system security boundary.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import subprocess
import sys
import venv
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

SAFE_ENV_KEYS = {
    "PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE",
    "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "COMSPEC", "PATHEXT", "LANG", "LC_ALL",
    "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS", "HOMEDRIVE", "HOMEPATH",
    "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "PIP_INDEX_URL", "PIP_EXTRA_INDEX_URL", "HTTPS_PROXY",
    "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy", "PIP_CERT",
}
SECRET_PATTERN = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|WEBHOOK)", re.I)
# pip output that means the package index could not be reached (no internet, a proxy or a firewall), as opposed to a
# requirement the agent got wrong
PIP_NETWORK_TROUBLE = re.compile(
    r"NewConnectionError|Failed to establish a new connection|connection broken by|Temporary failure in name "
    r"resolution|Name or service not known|getaddrinfo failed|nodename nor servname|Network is unreachable|"
    r"Connection refused|ConnectTimeoutError|ReadTimeoutError|Read timed out|ProxyError|SSLError|"
    r"CERTIFICATE_VERIFY_FAILED|Could not fetch URL", re.I)

SENTINEL_ENV = ("# Placed by Triumvirate. This empty .env stops '.env' loaders from searching parent\n"
                "# folders during tests. Real settings for a released agent go in that agent's own .env.\n")

GUARD_DIR = Path(__file__).resolve().parent / "sandbox_guard"


def write_sentinel_env(project_dir: Path) -> Path:
    """Put a comment-only .env in the project root (never overwrites a real one)."""
    p = Path(project_dir) / ".env"
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(SENTINEL_ENV, encoding="utf-8")
    return p


def clean_env(project_dir: Path, extra: dict[str, str] | None = None, *,
              network: str = "allow") -> dict[str, str]:
    """Environment for a child process. `network`: 'allow', 'block' or 'audit' (see sandbox_guard)."""
    env = {k: v for k, v in os.environ.items() if k in SAFE_ENV_KEYS and not SECRET_PATTERN.search(k)}
    pythonpath = str(project_dir)
    if network in {"block", "audit"}:
        pythonpath = str(GUARD_DIR) + os.pathsep + pythonpath
    env.update({
        "PYTHONPATH": pythonpath,
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
        "TRIUMVIRATE_SANDBOX": "1",
        "DRY_RUN": "1",
    })
    if network in {"block", "audit"}:
        env["TRIUMVIRATE_NO_NET"] = network
        env["TRIUMVIRATE_AUDIT_FILE"] = str(Path(project_dir) / ".sandbox_audit.jsonl")
    if extra:
        env.update({k: v for k, v in extra.items() if not SECRET_PATTERN.search(k)})
    return env


@dataclass
class CommandResult:
    returncode: int
    output: str
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out


@dataclass
class TestFailure:
    __test__ = False  # tell pytest this is not a test class
    nodeid: str
    message: str


@dataclass
class TestResult:
    __test__ = False
    total: int = 0
    passed: int = 0
    failed: int = 0
    errors: int = 0
    skipped: int = 0
    failures: list[TestFailure] = field(default_factory=list)
    output_tail: str = ""
    collection_error: bool = False
    timed_out: bool = False
    executed: list[str] = field(default_factory=list)   # every collected test id (file::name)
    skipped_ids: list[str] = field(default_factory=list)
    missing_locked: list[str] = field(default_factory=list)   # locked tests that did not run (set by the pipeline)
    process_failed: bool = False

    @property
    def ok(self) -> bool:
        return (self.total > 0 and self.failed == 0 and self.errors == 0
                and not self.collection_error and not self.timed_out and not self.missing_locked
                and not self.process_failed)

    def summary(self) -> str:
        if self.timed_out:
            return "TIMED OUT"
        if self.collection_error:
            return "COLLECTION ERROR (tests could not be imported)"
        if self.process_failed and not (self.failed or self.errors):
            return "TEST PROCESS FAILED (see pytest output)"
        text = (f"{self.passed}/{self.total} passed, {self.failed} failed, {self.errors} errors, "
                f"{self.skipped} skipped")
        if self.missing_locked:
            text += f"; {len(self.missing_locked)} LOCKED TEST(S) DID NOT RUN"
        return text

    def failure_report(self, max_chars: int = 6000) -> str:
        lines = [self.summary()]
        seen: dict[str, str] = {}
        for f in self.failures:
            # Repeated fixture errors often dominate the prompt. Keep every failing test id
            # and each distinct message, referring back only for byte-identical failures.
            message = f.message.strip()
            if message in seen:
                lines.append(f"--- {f.nodeid}\n(same failure as {seen[message]})")
            else:
                seen[message] = f.nodeid
                lines.append(f"--- {f.nodeid}\n{message[:1500]}")
        if self.missing_locked:
            lines.append("--- locked tests that were not collected, or were skipped (every locked test must run "
                         "and pass):\n" + "\n".join(self.missing_locked[:40]))
        if self.collection_error or (not self.failures and not self.ok):
            lines.append("--- pytest output (tail)\n" + self.output_tail[-3000:])
        text = "\n".join(lines)
        return text[:max_chars]

    def failed_ids(self) -> set[str]:
        return {f.nodeid for f in self.failures}


def _terminate_tree(proc: subprocess.Popen) -> None:
    """Kill a child process and everything it started."""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, timeout=30)
        else:
            import signal

            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                proc.kill()
    except Exception:  # noqa: BLE001 - best effort; fall through to plain kill
        pass
    try:
        proc.kill()
    except Exception:  # noqa: BLE001
        pass


def effective_network(configured: str, side_effect_tier: int = 0) -> str:
    """The network-guard mode a run actually gets (advisory council, Round 2, question G4).

    The configured default ("audit": allow but record every attempt) applies to tier-0/1 agents.
    Agents that spend money or take irreversible actions (tier 2) always run their tests and
    backtests with the network *blocked*, whatever the setting, because a test that falls through
    to a real call could place an order."""
    mode = str(configured or "audit").strip().lower()
    if mode not in {"allow", "block", "audit"}:
        mode = "audit"
    if int(side_effect_tier or 0) >= 2:
        return "block"
    return mode


AUDIT_FILE_NAME = ".sandbox_audit.jsonl"


def audit_entries(project_dir: Path) -> list[dict]:
    """Every attempt the network guard recorded for this sandbox (empty when none or when the guard was off)."""
    f = Path(project_dir) / AUDIT_FILE_NAME
    out: list[dict] = []
    try:
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except ValueError:
                out.append({"kind": "unreadable", "target": line[:200]})
    except OSError:
        return []
    return out


def audit_summary(project_dir: Path, mode: str) -> dict:
    """A short, owner-readable account of what the guard saw: mode, number of attempts, the first few targets."""
    entries = audit_entries(project_dir)
    targets: list[str] = []
    for e in entries:
        t = f"{e.get('kind', '?')} -> {e.get('target', '?')}"
        if t not in targets:
            targets.append(t)
    return {"mode": mode, "attempts": len(entries), "distinct": len(targets), "targets": targets[:12]}


def audit_line(summary: dict) -> str:
    mode = summary.get("mode", "audit")
    n = int(summary.get("attempts", 0))
    if mode == "allow":
        return "NETWORK GUARD: off ([sandbox] network = \"allow\"); nothing was recorded."
    if n == 0:
        return (f"NETWORK GUARD ({mode}): no attempt to reach the internet or read an outside .env was "
                f"{'blocked' if mode == 'block' else 'recorded'} during tests.")
    what = "blocked" if mode == "block" else "recorded (allowed)"
    first = "; ".join(summary.get("targets", [])[:3])
    return (f"NETWORK GUARD ({mode}): {n} attempt(s) to reach the internet or read an outside .env were {what} "
            f"during tests: {first}. See docs/SANDBOX_AUDIT.jsonl.")


def split_command(command: str, *, windows: bool | None = None) -> list[str]:
    """Split a command line into arguments. On Windows backslashes in paths are kept (posix=False), and one
    pair of surrounding quotes is removed from each argument so the program gets the plain value."""
    import shlex

    windows = (os.name == "nt") if windows is None else windows
    args = shlex.split(command, posix=not windows)
    if windows:
        args = [a[1:-1] if len(a) >= 2 and a[0] == a[-1] and a[0] in "\"'" else a for a in args]
    return args


class Sandbox:
    def __init__(self, project_dir: Path, env_dir: Path, *, test_timeout: int = 600,
                 pip_timeout: int = 900, system_site_packages: bool = False, network: str = "allow",
                 pytest_version: str | None = None):
        self.project_dir = Path(project_dir)
        self.env_dir = Path(env_dir)
        self.test_timeout = test_timeout
        self.pip_timeout = pip_timeout
        self.system_site_packages = system_site_packages
        self.network = network if network in {"allow", "block", "audit"} else "allow"
        self.pytest_version = pytest_version
        self.practice = False      # a simulated build: its made-up agent needs no environment, or internet, of its own
        self._python: Path | None = None

    # ---------------------------------------------------------------- environment
    def python(self) -> Path:
        return self._python or Path(sys.executable)

    def _venv_python(self) -> Path:
        if os.name == "nt":
            return self.env_dir / "Scripts" / "python.exe"
        return self.env_dir / "bin" / "python"

    def _pytest_requirement(self) -> str:
        if self.pytest_version:
            return f"pytest=={self.pytest_version}"
        try:
            import pytest  # noqa: PLC0415

            return f"pytest=={pytest.__version__}"
        except Exception:  # noqa: BLE001
            return "pytest>=8.0"

    def requirements(self) -> list[str]:
        """The packages the project's requirements.txt lists (none when it is missing or holds only comments)."""
        req = self.project_dir / "requirements.txt"
        if not req.exists():
            return []
        return [ln.strip() for ln in req.read_text(encoding="utf-8").splitlines()
                if ln.strip() and not ln.strip().startswith("#")]

    def install_failed_outside_the_project(self, res: CommandResult) -> bool:
        """True when a failed ensure_env() is a problem of this PC or its connection, which no change to the
        agent can fix: the venv could not be made, pytest alone could not be installed (the project lists no
        requirements), or pip could not reach the package index."""
        if res.ok:
            return False
        return (res.output.startswith("could not create virtual environment") or not self.requirements()
                or bool(PIP_NETWORK_TROUBLE.search(res.output)))

    def ensure_env(self) -> CommandResult:
        """Install requirements.txt (if it lists anything) plus pytest into a dedicated, clean venv. A project
        with no third-party dependencies gets one too, with only pytest, so a package its code imports but
        requirements.txt forgot fails here, as it would in the released agent's setup_and_test.bat, instead of
        passing on the packages Triumvirate itself has installed."""
        req = self.project_dir / "requirements.txt"
        reqs = self.requirements()
        if self.practice and not reqs:
            self._python = Path(sys.executable)
            return CommandResult(0, "practice build: nothing to install")
        pytest_req = self._pytest_requirement()
        digest = hashlib.sha256("\n".join(sorted(reqs + [pytest_req, str(self.system_site_packages)]))
                                .encode()).hexdigest()[:16]
        marker = self.env_dir / f".installed-{digest}"
        py = self._venv_python()
        if marker.exists() and py.exists():
            self._python = py
            return CommandResult(0, "dependencies already installed")
        if not py.exists():
            try:
                venv.EnvBuilder(system_site_packages=self.system_site_packages, with_pip=True,
                                clear=True).create(self.env_dir)
            except Exception as exc:  # noqa: BLE001
                return CommandResult(1, f"could not create virtual environment: {exc}")
        pip_args = [str(py), "-m", "pip", "install", "--disable-pip-version-check", "-q"]
        if reqs:
            pip_args += ["-r", str(req)]
        res = self.run(pip_args + [pytest_req], timeout=self.pip_timeout, network="allow")
        if res.ok:
            check = self.run([str(py), "-c", "import pytest; print(pytest.__version__)"], timeout=120)
            if not check.ok:
                return CommandResult(1, "pytest is not importable in the agent's environment after install:\n"
                                     + check.output[-1500:])
            for old in self.env_dir.glob(".installed-*"):
                old.unlink()
            marker.write_text("ok", encoding="utf-8")
            self._python = py
        return res

    # ---------------------------------------------------------------- running
    def run(self, args: list[str], *, timeout: int | None = None,
            extra_env: dict[str, str] | None = None, network: str | None = None) -> CommandResult:
        env = clean_env(self.project_dir, extra_env, network=network or self.network)
        popen_kwargs: dict = {}
        if os.name != "nt":
            popen_kwargs["start_new_session"] = True   # own process group, so the whole tree can be killed
        try:
            proc = subprocess.Popen(
                args, cwd=self.project_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", **popen_kwargs,
            )
        except OSError as exc:
            return CommandResult(-1, f"could not run {args[0]}: {exc}")
        try:
            out, _ = proc.communicate(timeout=timeout or self.test_timeout)
            return CommandResult(proc.returncode, out or "")
        except subprocess.TimeoutExpired:
            _terminate_tree(proc)
            try:
                out, _ = proc.communicate(timeout=30)
            except Exception:  # noqa: BLE001
                out = ""
            return CommandResult(-1, (out or "") + "\n[timed out; the test process and anything it started "
                                 "were terminated]", timed_out=True)

    def compile_check(self, files: list[str]) -> CommandResult:
        if not files:
            return CommandResult(0, "")
        code = ("import sys, py_compile\nbad=0\n"
                "for f in sys.argv[1:]:\n"
                "    try: py_compile.compile(f, doraise=True)\n"
                "    except py_compile.PyCompileError as e: print(e.msg); bad=1\n"
                "sys.exit(bad)\n")
        return self.run([str(self.python()), "-c", code, *files], timeout=120)

    def run_pytest(self, paths: list[str | Path], *, report_dir: Path,
                   required: dict[str, list[str]] | None = None) -> TestResult:
        """Run pytest on `paths`. `required` maps a test file (relative to the project, or absolute) to the
        test function names that must be collected and must not be skipped; any that did not run are
        listed in `missing_locked` and make the result not ok."""
        existing = [str(p) for p in paths if (self.project_dir / p).exists() or Path(p).is_absolute() and Path(p).exists()]
        if not existing:
            return TestResult(collection_error=False, output_tail="no test paths exist")
        report_dir.mkdir(parents=True, exist_ok=True)
        junit = report_dir / "junit.xml"
        if junit.exists():
            junit.unlink()
        args = [str(self.python()), "-m", "pytest", *existing, "-q", "-p", "no:cacheprovider",
                "--import-mode=importlib", f"--rootdir={self.project_dir}", f"--junitxml={junit}",
                "-o", "addopts=", "--color=no", "-o", "junit_family=xunit2"]
        res = self.run(args, timeout=self.test_timeout)
        result = parse_junit(junit) if junit.exists() else TestResult()
        result.output_tail = res.output[-6000:]
        result.timed_out = res.timed_out
        result.process_failed = res.returncode != 0
        if res.returncode in (2, 3, 4) or (res.returncode != 0 and result.total == 0):
            result.collection_error = True
        if res.returncode == 5:  # no tests collected
            result.collection_error = False
        if required:
            result.missing_locked = missing_required(result, required)
        return result

    def run_backtest(self, command: str, *, report_dir: Path) -> tuple[CommandResult, dict]:
        """Run a backtest command; metrics come from backtest_report.json or the last JSON line."""
        args = split_command(command)
        if args and args[0] in {"python", "python3", "py"}:
            args[0] = str(self.python())
        report = self.project_dir / "backtest_report.json"
        if report.exists():
            report.unlink()
        res = self.run(args, timeout=self.test_timeout)
        metrics: dict = {}
        if report.exists():
            try:
                metrics = json.loads(report.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                metrics = {}
        if not metrics:
            for line in reversed(res.output.strip().splitlines()):
                line = line.strip()
                if line.startswith("{") and line.endswith("}"):
                    try:
                        metrics = json.loads(line)
                        break
                    except json.JSONDecodeError:
                        continue
        report_dir.mkdir(parents=True, exist_ok=True)
        (report_dir / "backtest_output.txt").write_text(res.output, encoding="utf-8")
        return res, metrics if isinstance(metrics, dict) else {}


def parse_junit(path: Path) -> TestResult:
    r = TestResult()
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        r.collection_error = True
        return r
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    for suite in suites:
        for case in suite.iter("testcase"):
            r.total += 1
            nodeid = f"{case.get('classname', '')}::{case.get('name', '')}"
            r.executed.append(nodeid)
            fail = case.find("failure")
            err = case.find("error")
            skip = case.find("skipped")
            if fail is not None:
                r.failed += 1
                r.failures.append(TestFailure(nodeid, (fail.get("message") or "") + "\n" + (fail.text or "")))
            elif err is not None:
                r.errors += 1
                r.failures.append(TestFailure(nodeid, (err.get("message") or "") + "\n" + (err.text or "")))
            elif skip is not None:
                r.skipped += 1
                r.skipped_ids.append(nodeid)
            else:
                r.passed += 1
    return r


def _module_parts(classname: str) -> tuple[str, ...]:
    """The module path inside a junit `classname`, without any test-class components.

    pytest writes `tests.acceptance.test_orders` for a module-level test and
    `tests.acceptance.test_orders.TestOrders` (or `...TestOrders.Inner`) for a method in a test class;
    a file run by absolute path from outside the rootdir can appear as `..heldout.test_h`."""
    parts = [p for p in (classname or "").split(".") if p]
    while parts and parts[-1][:1].isupper():   # test classes are CamelCase; test modules are test_*.py
        parts.pop()
    return tuple(parts)


def _module_stem(classname: str) -> str:
    parts = _module_parts(classname)
    return parts[-1] if parts else ""


def _file_parts(file: str) -> tuple[str, ...]:
    p = Path(file)
    return tuple(x for x in p.with_suffix("").parts if x not in ("", "/", "\\", p.anchor))


def _same_module(exec_parts: tuple[str, ...], file_parts: tuple[str, ...]) -> bool:
    """True when the executed module and the required file are the same module: identical stems and
    identical as far back as both paths are known (so tests/unit/test_agent.py never stands in for
    heldout/test_agent.py)."""
    if not exec_parts or not file_parts or exec_parts[-1] != file_parts[-1]:
        return False
    k = min(len(exec_parts), len(file_parts))
    return exec_parts[-k:] == file_parts[-k:]


def executed_locked(result: TestResult, required: dict[str, list[str]]) -> dict[str, set[str]]:
    """For each required file, the locked test functions that ran and were not skipped in any instance."""
    skipped: set[tuple[tuple[str, ...], str]] = set()
    ran: dict[tuple[tuple[str, ...], str], bool] = {}
    for nodeid in result.executed:
        cls, _, name = nodeid.partition("::")
        key = (_module_parts(cls), name.split("[", 1)[0])
        if nodeid in result.skipped_ids:
            skipped.add(key)        # one skipped parametrised case means the locked test did not fully run
        else:
            ran[key] = True
    out: dict[str, set[str]] = {}
    for file, names in required.items():
        fparts = _file_parts(file)
        done: set[str] = set()
        for fn in names:
            hit = any(_same_module(eparts, fparts) and efn == fn for (eparts, efn) in ran)
            skip = any(_same_module(eparts, fparts) and efn == fn for (eparts, efn) in skipped)
            if hit and not skip:
                done.add(fn)
        out[file] = done
    return out


def missing_required(result: TestResult, required: dict[str, list[str]]) -> list[str]:
    """Locked tests (file -> function names) that were not collected, or were skipped in any instance."""
    done = executed_locked(result, required)
    missing: list[str] = []
    for file, names in required.items():
        for fn in names:
            if fn not in done.get(file, set()):
                missing.append(f"{file}::{fn}")
    return missing


def is_locked_nodeid(nodeid: str, required: dict[str, list[str]]) -> str | None:
    """The required file a junit node id belongs to, or None (class-based and module-level tests alike)."""
    cls, _, name = nodeid.partition("::")
    eparts = _module_parts(cls)
    fn = name.split("[", 1)[0]
    for file, names in required.items():
        if fn in names and _same_module(eparts, _file_parts(file)):
            return file
    return None


_OPS = {">=": lambda a, b: a >= b, "<=": lambda a, b: a <= b, ">": lambda a, b: a > b,
        "<": lambda a, b: a < b, "==": lambda a, b: a == b}


def check_thresholds(metrics: dict, thresholds: dict[str, str]) -> list[str]:
    """Return a list of unmet thresholds, e.g. {'win_rate': '>=0.55'}."""
    problems = []
    for name, rule in thresholds.items():
        m = re.match(r"^\s*(>=|<=|==|>|<)\s*(-?[\d.]+)\s*$", str(rule))
        if not m:
            problems.append(f"{name}: unreadable threshold '{rule}'")
            continue
        try:
            op, target = m.group(1), float(m.group(2))
        except ValueError:
            problems.append(f"{name}: unreadable threshold '{rule}'")
            continue
        if not math.isfinite(target):
            problems.append(f"{name}: threshold must be finite")
            continue
        value = metrics.get(name)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            problems.append(f"{name}: metric missing from backtest output (needs {rule})")
        elif not math.isfinite(value):
            problems.append(f"{name}: metric must be finite (needs {rule})")
        elif not _OPS[op](float(value), target):
            problems.append(f"{name} = {value} does not meet {rule}")
    return problems
