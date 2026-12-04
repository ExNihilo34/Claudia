"""Offline simulated provider (--mock and the test suite).

It plays out one scripted build of a small "WordCount" agent that exercises every path of the
pipeline: a failing first build fixed by the builder, a review finding fixed in remediation, a
hidden held-out test fixed by the debugger, and a final review of the debugger's change.
Token counts are estimated from text length so cost reports show realistic figures.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading

from triumvirate.providers.base import Completion, Message, Usage

SPEC = {
    "name": "WordCount", "package": "wordcount_agent", "version": "1.0.0",
    "summary": "Counts words in text and lists the most common words.",
    "purpose": "Give quick, reliable word statistics for any text from the command line or Python.",
    "users": "Anyone who wants quick text statistics; no programming needed for the command line.",
    "functions": ["Count the words in a piece of text", "List the most common words with their counts"],
    "capabilities": ["Reads text from the command line or standard input", "Case-insensitive, ignores punctuation"],
    "interface": {
        "public_api": [
            {"signature": "wordcount_agent.core.count_words(text: str) -> int",
             "behavior": "Number of whitespace-separated words; TypeError if text is not a string."},
            {"signature": "wordcount_agent.core.top_words(text: str, n: int = 3) -> list[tuple[str, int]]",
             "behavior": "Most common words, lower-cased, punctuation stripped, sorted by count then word; "
                         "[] for blank text; ValueError if n < 0."}],
        "cli": [{"command": "python -m wordcount_agent \"some text\" --top 3",
                 "behavior": "Prints 'words: N' then one 'word: count' line per top word."}]},
    "requirements": [
        {"id": "R1", "text": "count_words returns the number of whitespace-separated words.", "verification": "test"},
        {"id": "R2", "text": "count_words raises TypeError when text is not a string.", "verification": "test"},
        {"id": "R3", "text": "top_words is case-insensitive, ignores punctuation, and sorts by count (high to low) "
                             "then alphabetically.", "verification": "test"},
        {"id": "R4", "text": "top_words returns an empty list for blank text.", "verification": "test"},
        {"id": "R5", "text": "The command line prints 'words: N' for the given text.", "verification": "test"},
        {"id": "R6", "text": "top_words raises ValueError when n is negative.", "verification": "test"}],
    "targets": {"latency": "under 1 second for 1 MB of text"},
    "side_effect_tier": 0,
    "permissions": ["Read text given on the command line or standard input"],
    "prohibited_actions": ["Network access", "Writing files"],
    "approvals": [], "credentials": [], "dependencies": [],
    "data_handling": ["Text is processed in memory and never stored"],
    "failure_handling": ["Invalid arguments produce a clear error message"],
    "backtest": {"enabled": False},
    "conditions_of_use": ["Free to use; no external services or running costs."],
    "exclusions": ["No language detection or stemming"],
}

ACCEPTANCE = '''"""Acceptance tests for WordCount (written from the contract only)."""
import subprocess
import sys

from wordcount_agent.core import count_words, top_words


def test_r1_counts_whitespace_separated_words():
    """R1: count_words counts whitespace-separated words."""
    assert count_words("alpha beta\\tgamma\\ndelta") == 4


def test_r3_top_words_case_insensitive_sorted():
    """R3: case-insensitive, punctuation ignored, sorted by count then word."""
    assert top_words("The cat. the CAT, a dog!", 2) == [("cat", 2), ("the", 2)]


def test_r5_cli_prints_word_count():
    """R5: the command line prints the word count."""
    out = subprocess.run([sys.executable, "-m", "wordcount_agent", "a b c"],
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0
    assert "words: 3" in out.stdout
'''

HELDOUT = '''"""Held-out tests for WordCount (hidden from the builder)."""
import pytest

from wordcount_agent.core import count_words, top_words


def test_r2_count_words_rejects_non_string():
    """R2: TypeError for non-string input."""
    with pytest.raises(TypeError):
        count_words(None)


def test_r4_blank_text_gives_empty_list():
    """R4: blank text gives an empty list."""
    assert top_words("   ") == []


def test_r6_negative_n_rejected():
    """R6: negative n raises ValueError."""
    with pytest.raises(ValueError):
        top_words("a b", -1)
'''

FILES = {
    "wordcount_agent/__init__.py": '"""WordCount agent."""\n\n__version__ = "1.0.0"\n',
    "wordcount_agent/core.py": '''"""Word counting core."""

import re
from collections import Counter

WORD_RE = re.compile(r"[A-Za-z']+")


def count_words(text: str) -> int:
    """Return the number of whitespace-separated words in text."""
    return len(text.split())


def top_words(text: str, n: int = 3) -> list[tuple[str, int]]:
    """Return the n most common words with their counts."""
    counts = Counter(WORD_RE.findall(text))
    return counts.most_common(n)
''',
    "wordcount_agent/__main__.py": '''"""Command-line entry point: python -m wordcount_agent "some text"."""

import argparse
import sys

from wordcount_agent.core import count_words, top_words


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="wordcount_agent", description="Count words in text.")
    parser.add_argument("text", nargs="?", help="text to analyse (reads standard input if omitted)")
    parser.add_argument("--top", type=int, default=3, help="how many top words to show")
    args = parser.parse_args(argv)
    text = args.text if args.text is not None else sys.stdin.read()
    print(f"words: {count_words(text)}")
    for word, count in top_words(text, args.top):
        print(f"{word}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
''',
    "tests/unit/test_core.py": '''from wordcount_agent.core import count_words


def test_count_simple():
    assert count_words("one two  three") == 3


def test_count_empty():
    assert count_words("") == 0
''',
    "requirements.txt": "# No third-party dependencies.\n",
    "README.md": "# WordCount\n\nCounts words.\n\n```\npython -m wordcount_agent \"some text\" --top 3\n```\n",
    ".env.example": "# No environment variables are required.\n",
}

SELFFIX = '''<<<EDIT wordcount_agent/core.py>>>
<<<SEARCH>>>
    counts = Counter(WORD_RE.findall(text))
    return counts.most_common(n)
<<<REPLACE>>>
    counts = Counter(w.lower() for w in WORD_RE.findall(text))
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return ranked[:n]
<<<END>>>
<<<NOTES>>>
top_words was case-sensitive and did not break ties alphabetically.
<<<END>>>
'''

REMEDIATE = '''<<<EDIT wordcount_agent/core.py>>>
<<<SEARCH>>>
    """Return the number of whitespace-separated words in text."""
    return len(text.split())
<<<REPLACE>>>
    """Return the number of whitespace-separated words in text."""
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    return len(text.split())
<<<END>>>
<<<FILE tests/unit/test_types.py>>>
import pytest

from wordcount_agent.core import count_words


def test_rejects_non_string():
    with pytest.raises(TypeError):
        count_words(123)
<<<END>>>
<<<DISPOSITIONS>>>
[{"id": "F1", "status": "fixed", "reason": "added type check", "evidence": "tests/unit/test_types.py::test_rejects_non_string"}]
<<<END>>>
'''

DEBUG = '''<<<HYPOTHESIS>>>
top_words slices with a negative n instead of rejecting it, so R6 fails.
<<<END>>>
<<<EDIT wordcount_agent/core.py>>>
<<<SEARCH>>>
    counts = Counter(w.lower() for w in WORD_RE.findall(text))
<<<REPLACE>>>
    if n < 0:
        raise ValueError("n must be zero or positive")
    counts = Counter(w.lower() for w in WORD_RE.findall(text))
<<<END>>>
'''

PLAN = {"files": [{"path": p, "purpose": "see contract"} for p in FILES],
        "dependencies": [], "design_notes": ["Pure standard library; no external services."]}


def _respond(template: str, prompt: str, context: str) -> str:
    if template == "ping":
        return "OK"
    if template == "acceptance_fix":
        tests = re.findall(r"^(tests/acceptance/\S+::\S+|heldout/\S+::\S+)", prompt, re.M)
        return json.dumps({"verdicts": [{"test": t, "verdict": "test_correct",
                                         "reason": "The test follows the contract."} for t in tests]})
    if template == "council_member":
        return json.dumps({"questions": ["Should it read files too, or only text you type?"],
                           "risks": ["Very large inputs could be slow"],
                           "suggestions": ["Keep it standard-library only"],
                           "spec_updates": {"name": "WordCount", "summary": SPEC["summary"]}})
    if template == "synthesizer":
        alone = prompt.rstrip().endswith("(none this turn)")
        return json.dumps({"reply": ("Noted - I have updated the draft myself." if alone else
                                     "Here is the plan: a small WordCount tool that counts words and lists the "
                                     "most common ones. It needs no keys and makes no network calls. "
                                     "Type /done when you are happy."),
                           "spec_updates": {k: SPEC[k] for k in ("name", "package", "summary", "functions")},
                           "remove_fields": [],
                           "ready": True})
    if template == "triage":
        msg = prompt.split("USER'S NEW MESSAGE:", 1)[-1].strip()
        substantive = len(msg.split()) >= 6 or "?" in msg or any(
            w in msg.lower() for w in ("add", "also", "new", "instead", "change", "should", "risk"))
        return json.dumps({"mode": "council" if substantive else "answer",
                           "reason": "new material" if substantive else "an answer to a question"})
    if template == "json_repair":
        broken = prompt.split("BROKEN ANSWER:", 1)[-1]
        start, end = broken.find("{"), broken.rfind("}")
        if start == -1 or end == -1:
            start, end = broken.find("["), broken.rfind("]")
        body = broken[start:end + 1] if start != -1 and end != -1 else "{}"
        return re.sub(r",\s*([}\]])", r"\1", body)
    if template in {"finalize_spec", "revise_spec"}:
        return "```json\n" + json.dumps(SPEC, indent=1) + "\n```"
    if template == "spec_check":
        return json.dumps({"blocking": [], "minor": ["Consider documenting the output format."]})
    if template == "analyze_attachments":
        agent = "wordcount_agent" in prompt
        return json.dumps({"briefing": "The attachment contains a small word-counting agent." if agent
                           else "The attachments contain reference material.",
                           "existing_agent": {"present": agent, "name": "WordCount", "package": "wordcount_agent",
                                              "summary": SPEC["summary"], "weaknesses": ["Few unit tests"],
                                              "improvements": ["Add more edge-case tests"]},
                           "data_files": [], "reference_docs": []})
    if template in {"acceptance", "acceptance_more"}:
        return (f"<<<FILE tests/acceptance/test_wordcount.py>>>\n{ACCEPTANCE}<<<END>>>\n"
                f"<<<FILE heldout/test_hidden.py>>>\n{HELDOUT}<<<END>>>\n")
    if template == "coverage":
        ids = re.findall(r"^(R[\w-]+) \[", prompt, re.M)
        return json.dumps({"coverage": {i: "covered" for i in ids}, "notes": []})
    if template == "plan":
        return json.dumps(PLAN)
    if template == "build":
        section = prompt.split("FILES TO WRITE NOW", 1)[-1].split("CURRENT CONTENT", 1)[0]
        paths = re.findall(r"^- (\S+) - ", section, re.M)
        out = []
        for p in paths:
            body = FILES.get(p, f"# {p}\n")
            out.append(f"<<<FILE {p}>>>\n{body}<<<END>>>")
        out.append("<<<NOTES>>>\n- Words are runs of letters and apostrophes.\n<<<END>>>")
        return "\n".join(out)
    if template == "selffix":
        return SELFFIX
    if template == "review":
        return json.dumps({"findings": [
            {"id": "F1", "severity": "major", "location": "wordcount_agent/core.py:10", "requirement": "R2",
             "issue": "count_words does not raise TypeError for non-string input",
             "consequence": "None input raises AttributeError instead of the contracted TypeError",
             "evidence": "count_words(None) -> AttributeError", "verification": "count_words(None) raises TypeError"},
            {"id": "F2", "severity": "suggestion", "location": "README.md", "issue": "README could show output",
             "consequence": "minor", "evidence": "", "verification": ""}],
            "coverage": {}, "summary": "Mostly correct; one contract violation."})
    if template == "remediate":
        return REMEDIATE
    if template == "verify_resolutions":
        return json.dumps({"verdicts": [{"id": "F1", "status": "resolved", "note": "type check added with test"}],
                           "new_findings": []})
    if template == "debug":
        return DEBUG
    if template == "final_review":
        return json.dumps({"approved": True, "findings": [], "summary": "The fix addresses the root cause."})
    if template == "lessons":
        return json.dumps({"lessons": ["Validate argument types at public function boundaries and raise TypeError.",
                                       "Reject negative counts explicitly instead of relying on slicing."]})
    return "{}"


class MockProvider:
    def __init__(self, name: str):
        self.name = name
        self._seen: set[str] = set()
        self._lock = threading.Lock()

    def complete(self, *, model: str, system: str, context: str, prompt: str,
                 history: list[Message] | None, max_output_tokens: int,
                 effort: str | None = None, cache_key: str | None = None) -> Completion:
        m = re.match(r"ROLE:\s*(\w+)", system.strip())
        template = m.group(1) if m else ""
        text = _respond(template, prompt, context)
        hist = sum(len(x.content) for x in history or [])
        ctx_tokens = len(context) // 4
        usage = Usage(input_tokens=(len(system) + len(prompt) + hist) // 4, output_tokens=max(1, len(text) // 4))
        if ctx_tokens:
            key = hashlib.sha256(context.encode()).hexdigest()
            with self._lock:
                seen = key in self._seen
                self._seen.add(key)
            if len(context) >= 4000 and seen:
                usage.cached_input_tokens = ctx_tokens
            elif len(context) >= 4000 and self.name == "anthropic":
                usage.cache_write_tokens = ctx_tokens
            else:
                usage.input_tokens += ctx_tokens
        return Completion(text=text, usage=usage, model=model)
