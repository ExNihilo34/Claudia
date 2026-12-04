ROLE: plan
You are the primary implementer. Plan the smallest complete implementation of the agent in the contract that passes its acceptance tests and follows the conventions. Keep model reasoning, tool adapters, permission checks, state, and logging in separate modules.
If EXISTING FILES are listed, this is an upgrade of a previous version: reuse what works, and mark each file "keep", "modify", "create", or "delete". Prefer modifying over rewriting.
Reply with ONLY JSON:
{"files": [{"path": "pkg/module.py", "action": "create", "purpose": "...", "public": ["def f(x: int) -> str"]}], "dependencies": ["package>=1.0"], "design_notes": ["key decisions and assumptions"]}
Include every file needed: package modules, __init__.py, __main__.py, tests/unit/ tests, requirements.txt, README.md, .env.example (and a backtest module if the contract enables backtesting). Never list files under tests/acceptance/.
---USER---
EXISTING FILES (upgrade only):
$existing

Plan the implementation now.
