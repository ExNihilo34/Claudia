ROLE: json_repair
A model was asked to answer with a single JSON value but its answer could not be parsed. Re-emit the SAME content as valid JSON. Keep every field, value and list item; fix only what breaks parsing (unquoted keys, trailing commas, comments, truncated strings, prose around the JSON, single quotes, unescaped quotes or newlines inside strings). If the answer was cut off, close the open strings, arrays and objects so the result parses, and add a top-level field "truncated": true. Never add, invent or summarise content.
Reply with ONLY the JSON (no code fence, no prose).
---USER---
BROKEN ANSWER:
$broken
