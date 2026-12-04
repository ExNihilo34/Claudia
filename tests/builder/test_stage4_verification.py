"""Independent Stage 4 and Stage 5 failure cases; no vendor requests or real credentials."""
import json
import os
import sys
from pathlib import Path

import pytest

from triumvirate.backtest import backtest_agent
from triumvirate.pipeline import Escalation, Pipeline, RunState
from triumvirate.pricing import PriceBook
from triumvirate.providers.base import Completion, ProviderError, Usage, classify_provider_error, with_retries
from triumvirate.providers.mock import SPEC
from triumvirate.runtime import make_router
from triumvirate.sandbox import Sandbox, TestResult, check_thresholds
from triumvirate.ui import ScriptedUI
from triumvirate.usage import Budget, BudgetExceeded
from triumvirate.workspace import LockedPathError, Workspace


def pipeline(cfg, tmp_path):
    run = tmp_path / 'run'
    router = make_router(cfg, mock=True, run_dir=run, run_id='stage4', budget=Budget(15))
    return Pipeline(cfg, router, ScriptedUI([]), run,
                    RunState(run_id='stage4', spec=SPEC, mock=True, approved_at='test'))


@pytest.mark.parametrize('answer', ['{}', '{"approved":false,"findings":[]}',
                                  '{"approved":"true","findings":[]}',
                                  '{"approved":true,"findings":["unparsed major"]}'])
def test_final_review_requires_explicit_valid_approval(cfg, tmp_path, monkeypatch, answer):
    p = pipeline(cfg, tmp_path)
    p.loops['final_review_rounds'] = 0
    monkeypatch.setattr(p.ws, 'changed_since', lambda snap: True)
    monkeypatch.setattr(p, 'run_full_suite', lambda name: (TestResult(total=1, passed=1), 'pass'))
    monkeypatch.setattr(p.router, 'call', lambda *a, **kw: Completion(answer, Usage(), 'mock'))
    with pytest.raises(Escalation):
        p.stage_final_review()
    assert not p.state.results.get('final_review', {}).get('approved')


def test_final_review_avoids_empty_debugger_loops_and_accepts_case_variants(cfg, tmp_path, monkeypatch):
    p = pipeline(cfg, tmp_path)
    p.loops['final_review_rounds'] = 2
    monkeypatch.setattr(p.ws, 'changed_since', lambda snap: True)
    monkeypatch.setattr(p, 'run_full_suite', lambda name: (TestResult(total=1, passed=1), 'pass'))
    calls = []
    def fake_call(role, template, *a, **kw):
        calls.append(role)
        return Completion('{"approved":false,"findings":[]}', Usage(), 'mock')
    monkeypatch.setattr(p.router, 'call', fake_call)
    with pytest.raises(Escalation):
        p.stage_final_review()
    assert calls == ['final_reviewer']

    p2 = pipeline(cfg, tmp_path / 'case')
    p2.loops['final_review_rounds'] = 0
    monkeypatch.setattr(p2.ws, 'changed_since', lambda snap: True)
    monkeypatch.setattr(p2, 'run_full_suite', lambda name: (TestResult(total=1, passed=1), 'pass'))
    monkeypatch.setattr(p2.router, 'call', lambda *a, **kw: Completion(
        '{"approved":false,"findings":[{"id":"Z1","severity":"Major","issue":"bug"}]}', Usage(), 'mock'))
    with pytest.raises(Escalation) as exc:
        p2.stage_final_review()
    assert 'did not approve' in str(exc.value)
    assert p2.state.open_findings and p2.state.open_findings[0]['severity'] == 'major'


def test_backtest_nonzero_exit_cannot_pass(cfg, tmp_path):
    agent = tmp_path / 'agent'
    (agent / 'docs').mkdir(parents=True)
    (agent / 'tests').mkdir()
    (agent / 'tests/test_ok.py').write_text('def test_ok(): assert True\n')
    (agent / 'bt.py').write_text('import sys\nprint(\'{"score":1}\')\nsys.exit(7)\n')
    spec = dict(SPEC, backtest={'enabled': True, 'command': 'python bt.py', 'metrics': {'score': '>=1'}})
    (agent / 'docs/spec.json').write_text(json.dumps(spec))
    ok, report = backtest_agent(agent, cfg)
    assert not ok, report
    assert 'RESULT: FAIL' in report


@pytest.mark.parametrize('value', [float('inf'), float('-inf'), float('nan'), True])
def test_backtest_metrics_must_be_finite_numbers(value):
    assert check_thresholds({'score': value}, {'score': '>=0' if value != float('-inf') else '<=0'})


def test_malformed_numeric_threshold_is_a_reported_failure():
    assert check_thresholds({'score': 1}, {'score': '>=1.2.3'})


@pytest.mark.skipif(os.name != 'nt', reason='Windows case-insensitive filesystem')
def test_case_variant_cannot_overwrite_locked_tests(tmp_path):
    ws = Workspace(tmp_path, locked_prefixes=('tests/acceptance',))
    ws.write('tests/acceptance/test_a.py', 'original', force=True)
    with pytest.raises(LockedPathError):
        ws.write('TESTS/ACCEPTANCE/test_a.py', 'changed')
    assert ws.read('tests/acceptance/test_a.py') == 'original'


@pytest.mark.parametrize('reader', ['open(p).read()', 'Path(p).read_text()', 'Path(p).read_bytes()'])
def test_guard_blocks_normal_outside_env_readers(tmp_path, reader):
    work = tmp_path / 'project'
    work.mkdir()
    outside = tmp_path / '.env'
    outside.write_text('DUMMY_ONLY=not-a-real-secret')
    code = f'from pathlib import Path\np={str(outside)!r}\n{reader}\n'
    r = Sandbox(work, tmp_path / 'env', network='block').run([sys.executable, '-c', code])
    assert not r.ok, 'An ordinary file reader bypassed the outside-.env guard'
    assert 'not allowed during Triumvirate tests' in r.output


def test_pytest_failure_exit_overrides_passing_xml(cfg, tmp_path):
    (tmp_path / 'test_ok.py').write_text('def test_ok(): assert True\n')
    (tmp_path / 'conftest.py').write_text(
        'def pytest_sessionfinish(session, exitstatus):\n    session.exitstatus = 1\n')
    r = Sandbox(tmp_path, tmp_path / 'env').run_pytest(['test_ok.py'], report_dir=tmp_path / 'report')
    assert r.passed == 1
    assert not r.ok, 'A nonzero pytest exit was lost when its XML contained only passing tests'
    p = pipeline(cfg, tmp_path / 'pipe')
    findings = p._test_findings(r, r.failure_report())
    assert findings and findings[0]['severity'] == 'blocker'


def test_full_output_cap_is_reserved_before_provider_call(cfg, tmp_path, monkeypatch):
    router = make_router(cfg, mock=True, run_dir=tmp_path / 'r', run_id='cost', budget=Budget(.015))
    router.prices._table['gemini-4-argon'] = {'input': 0, 'output': 20}
    calls = []
    def complete(**kw):
        calls.append(kw)
        return Completion('ok', Usage(output_tokens=1000), kw['model'])
    monkeypatch.setattr(router.providers['gemini'], 'complete', complete)
    with pytest.raises(BudgetExceeded):
        router.call('reviewer', 'ping', max_output_tokens=1000)
    assert calls == []
    book = PriceBook({'m': {'input': 2.0, 'cache_write': 5.0, 'output': 10.0}})
    assert book.projected('m', 1_000_000, 100_000) == pytest.approx(5.0 + 1.0)


def test_cache_distinguishes_generation_settings(cfg, tmp_path):
    router = make_router(cfg, mock=True, run_dir=tmp_path / 'r', run_id='cache')
    router.call('reviewer', 'ping', max_output_tokens=1000)
    second = router.call('reviewer', 'ping', max_output_tokens=2000)
    assert not second.cached_response
    assert len(router.ledger.calls()) == 2


def test_http_400_does_not_retry_because_message_mentions_rate():
    class BadRequest(Exception):
        status_code = 400
    calls = []
    def call():
        calls.append(1)
        raise BadRequest('invalid rate parameter')
    with pytest.raises(ProviderError) as exc:
        with_retries(call, sleep=lambda _: None)
    assert len(calls) == 1
    assert classify_provider_error(str(exc.value))[0] == 'request'


def test_release_rechecks_backtest_after_final_review_edits(cfg, tmp_path, monkeypatch):
    p = pipeline(cfg, tmp_path)
    monkeypatch.setattr(p, 'run_full_suite', lambda name: (TestResult(total=1, passed=1), 'pass'))
    monkeypatch.setattr(p, '_backtest_problems', lambda: ['score regressed after final-review fix'])
    monkeypatch.setattr(p, '_release_dir', lambda: pytest.fail('Published a candidate with a failed backtest'))
    with pytest.raises(Escalation):
        p.stage_release()
