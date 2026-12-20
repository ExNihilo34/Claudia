"""Speed yardstick for Claudia's every-minute background pass (no keys, no network, nothing real touched).

Run:  python tools/speed_check.py [proposals] [usage_lines]
It builds a throw-away queue and usage file in a temp folder and times the reads the scheduler makes each
minute. Each weekly iteration runs this before and after its changes, so "more efficient" is a number.
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from claudia.ledger import UsageLedger  # noqa: E402
from claudia.proposals import Proposal, ProposalStore  # noqa: E402

READS_PER_TICK = 6     # scheduler_tick asks the store about this many times a minute
TICKS = 30


def main() -> int:
    n_props = int(sys.argv[1]) if len(sys.argv) > 1 else 200
    n_usage = int(sys.argv[2]) if len(sys.argv) > 2 else 5000
    now = datetime(2026, 1, 15, tzinfo=timezone.utc)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        store = ProposalStore(root / "queue")
        for i in range(n_props):
            store.save(Proposal.from_dict({
                "id": f"P20260101-{i:06x}", "created_at": (now - timedelta(hours=i)).isoformat(),
                "author": "A", "target_agent": "B", "problem": "p" * 200, "change": f"change {i}",
                "expected_gain": "g", "metric": "replies_per_day", "status": "measured",
                "history": [{"ts": now.isoformat(), "from": "new", "to": "measured", "note": "n" * 80}] * 6,
            }))
        usage = root / "usage.jsonl"
        usage.write_text("".join(json.dumps({"ts": now.isoformat(), "model": "m", "input_tokens": 900,
                                             "output_tokens": 200, "cost": 0.001}) + "\n"
                                 for _ in range(n_usage)), encoding="utf-8")
        ledger = UsageLedger(usage, adapter=None, monthly_cap=50.0, clock=lambda: now)

        start = time.perf_counter()
        for _ in range(TICKS):
            for _ in range(READS_PER_TICK):
                store.by_status("shipped")
        store_ms = (time.perf_counter() - start) * 1000 / TICKS

        start = time.perf_counter()
        for _ in range(TICKS):
            ledger.spent_this_month()
        ledger_ms = (time.perf_counter() - start) * 1000 / TICKS

    print(json.dumps({"proposals": n_props, "usage_lines": n_usage,
                      "queue_reads_ms_per_tick": round(store_ms, 2),
                      "spend_check_ms": round(ledger_ms, 2)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
