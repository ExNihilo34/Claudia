import json

from triumvirate.council import SPEC_SCHEMA
from triumvirate.protocol import prompt_json
from triumvirate.sandbox import TestFailure, TestResult


def test_compact_prompt_json_preserves_values_and_literal_whitespace():
    data = {'description': 'first  line\n  indented', 'unicode': 'caf\u00e9',
            'evidence': [{'issue': 'quote " slash \\', 'required': True}]}
    assert json.loads(prompt_json(data)) == data
    assert len(prompt_json(data)) < len(json.dumps(data))


def test_shared_failure_evidence_retains_all_nodes_and_distinct_messages():
    common = 'Fixture failed: ' + 'dependency unavailable; ' * 30
    failures = [TestFailure(f'tests.test_api::test_{i}', common) for i in range(12)]
    failures.append(TestFailure('tests.test_api::test_unique', 'different error'))
    result = TestResult(total=13, errors=13, failures=failures)
    report = result.failure_report(20000)
    assert report.count(common.strip()) == 1
    assert 'different error' in report
    assert all(f.nodeid in report for f in failures)
    assert len(report) < sum(len(f.message) for f in failures) / 2


def test_similar_but_not_identical_errors_are_not_collapsed():
    result = TestResult(total=2, failed=2, failures=[TestFailure('test_a', 'expected 1, got 2'),
                                                  TestFailure('test_b', 'expected 1, got 3')])
    report = result.failure_report()
    assert 'expected 1, got 2' in report and 'expected 1, got 3' in report
    assert 'same failure as' not in report


def test_contract_schema_keeps_required_safety_fields():
    schema = json.loads(SPEC_SCHEMA)
    assert {'permissions', 'prohibited_actions', 'approvals', 'requirements', 'backtest',
            'credentials', 'failure_handling', 'side_effect_tier'} <= schema.keys()
