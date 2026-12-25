"""What an answer costs: the size of what Claudia sends the model for a dozen ordinary questions.

Run:  python tools/answer_cost.py
Uses the made-up demo fleet in a temporary folder. No key, no network, no model call: the prompt is built and measured.
Tokens are estimated at four characters each; the price is the ledger's default. (New in 4.3.0.)
"""

from __future__ import annotations

import json
import statistics
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

QUESTIONS = ["How is Key doing?", "Which agent is in the best shape?", "What shipped this week?", "What's in the queue?",
             "Why is NineS not answering?", "How much have you spent this month?", "Any errors I should know about?", "Is Zapp trading?",
             "What changed in Meowth?", "Did the last build fail?", "Good morning", "What needs me today?"]


def main() -> int:
    from claudia import answers, ledger
    from claudia_desktop import demo
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        engine = demo.Engine(demo.build(Path(tmp) / "Fleet"))
        sizes = [(len(answers.SYSTEM_PROMPT) + len(answers.gather_context(q, engine.ctx)[0]) + len(q)) // 4 for q in QUESTIONS]
    for q, n in zip(QUESTIONS, sizes):
        print(f"{n:6}  {q}")
    typical = statistics.median(sizes)
    print(json.dumps({"questions": len(sizes), "input_tokens_median": typical, "input_tokens_max": max(sizes), "input_tokens_all": sum(sizes),
                      "input_usd_per_100_typical": round(typical * 100 * ledger.DEFAULT_INPUT_PRICE / 1e6, 4)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
