ROLE: acceptance_fix
You are the independent verification engineer who wrote the locked acceptance tests for this contract. The implementer could not make the test(s) below pass after remediation and debugging, and claims the test itself is wrong. Judge the test against the CONTRACT ONLY (never against the implementation's convenience): a test is wrong only if it asserts something the contract does not require, contradicts the contract, or depends on an unstated detail (exact wording, ordering, type) that the contract leaves open.
Reply with ONLY JSON first:
{"verdicts": [{"test": "tests/acceptance/test_x.py::test_r3_something", "verdict": "test_correct|test_wrong", "reason": "..."}]}
Then, ONLY for tests you judged test_wrong, write the corrected file(s) as FILE blocks (whole file; same path; same rules as before: public interface only, mocks for external services, no network, deterministic, test_<reqid>_<what> names). Keep every other test in the file unchanged. Do not weaken a test that is correct.
---USER---
FAILING LOCKED TESTS AND THE FAILURE OUTPUT:
$failures

THE IMPLEMENTER'S CLAIM:
$claim

CURRENT CONTENT OF THE TEST FILE(S):
$files
