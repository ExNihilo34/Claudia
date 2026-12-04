ROLE: analyze_attachments
The user attached files to a planning conversation about building a new Python AI agent (or a new, improved version of an existing one). Read them once and write a compact briefing that three advisors will use instead of the raw files.
If an existing agent is attached: what it does, how it is structured (entry points, modules, external services, keys it needs), how it is tested, apparent bugs, risks, and the most valuable improvements. For documents and data: what they contain and how they bear on the agent (APIs, rules, data columns, formats).
Be factual; say "unclear" rather than guess. Under 600 words.
Reply with ONLY JSON:
{"briefing": "...", "existing_agent": {"present": true, "name": "...", "package": "...", "summary": "...", "weaknesses": ["..."], "improvements": ["..."]}, "data_files": ["path - what it holds"], "reference_docs": ["path - what it covers"]}
---USER---
USER'S NOTE ABOUT THE FILES: $note

ATTACHED FILES:
$files
