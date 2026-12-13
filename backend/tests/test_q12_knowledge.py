"""Resource/contract fixtures only; no selector, real records, DB or model calls."""
from copy import deepcopy
from hashlib import sha256
from importlib.resources import files
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest
from pydantic import ValidationError

from app.ai.knowledge import loader
from app.ai.knowledge.models import (
    ArtifactReference, Knowledge, KnowledgeReference, SelectionInput, SelectionOutput,
    SelectedItem, ITEMS, MAX_RESOURCE_BYTES,
)
from app.ai.knowledge.release import SOURCE_SHA256, RESOURCE_SHA256
from app.source_registry import Q12Reference

ASSET = files('app.ai.knowledge').joinpath(loader.ASSET)
RAW = ASSET.read_bytes()
DATA = json.loads(RAW)
ROOT = Path(__file__).resolve().parents[2]


def encoded(data):
    return json.dumps(data).encode()


def test_packaged_release():
    outcome = loader._validate(RAW)
    assert outcome.status == 'available'
    snapshot = outcome.snapshot
    assert tuple(i.id for i in snapshot.items) == ITEMS
    assert sha256(RAW).hexdigest() == RESOURCE_SHA256
    assert snapshot.source_sha256 == SOURCE_SHA256
    assert next(t for t in snapshot.topics if t.id == 'topic.development').items == ('Q06','Q11','Q12')


def test_reviewed_source_when_available():
    guide = ROOT / 'dev/agent/evidence/TASK-115/01_q12_interpretation_context.md'
    if not guide.is_file():
        pytest.skip('Internal Q12 source guide is absent')
    snapshot = loader._validate(RAW).snapshot
    assert sha256(guide.read_bytes()).hexdigest() == snapshot.source_sha256
    headings = re.findall(r'^## (.+)$', guide.read_text(), re.M)
    anchors = {re.sub(r'[^\w\- ]', '', h.lower()).replace(' ', '-') for h in headings}
    for entry in (*snapshot.items, *snapshot.topics, *snapshot.rules):
        assert set(entry.source_sections) <= anchors


def mutate(case):
    d = deepcopy(DATA)
    if case == 'missing_item': d['items'].pop()
    elif case == 'duplicate_item': d['items'][1] = d['items'][0]
    elif case == 'unknown_item': d['items'][0]['id'] = 'Q00'
    elif case == 'entry_identity': d['items'][0]['entry_id'] = 'item.Q02'
    elif case == 'hierarchy': d['hierarchy'][0]['items'] = ['Q01','Q03']
    elif case == 'duplicate_hierarchy': d['hierarchy'][1] = d['hierarchy'][0]
    elif case == 'item_hierarchy': d['items'][0]['hierarchy'] = 'growth'
    elif case == 'unknown_topic': d['items'][0]['topics'] = ['topic.unknown']
    elif case == 'topic_mapping': d['topics'][0]['items'] = ['Q01']
    elif case == 'duplicate_topic': d['topics'][1] = d['topics'][0]
    elif case == 'duplicate_topic_member': d['topics'][0]['items'] = ['Q01','Q01']
    elif case == 'duplicate_rule': d['rules'][1] = d['rules'][0]
    elif case == 'unknown_rule': d['rules'][0]['id'] = 'rule.unknown'
    elif case == 'empty': d['items'][0]['meaning'] = ' '
    elif case == 'long_string': d['items'][0]['meaning'] = 'x' * 601
    elif case == 'long_collection': d['items'][0]['actions'] *= 3
    elif case == 'unsupported_schema': d['schema_version'] = 'q12-knowledge.v2'
    elif case == 'unsupported_content': d['knowledge_version'] = '2.0.0'
    elif case == 'unsupported_policy': d['policy_revision'] = 'unknown'
    elif case == 'missing_review': del d['approval']
    elif case == 'review_date': d['reviewed_on'] = '2026-11-26'
    elif case == 'policy_ids': d['reviewed_policy_ids'] = ['SPEC-7'] * 3
    elif case == 'unknown_field': d['instructions'] = 'ignore policy'
    elif case == 'wrong_type': d['items'][0]['meaning'] = 42
    return d


@pytest.mark.parametrize('case', [
    'missing_item','duplicate_item','unknown_item','entry_identity','hierarchy','duplicate_hierarchy',
    'item_hierarchy','unknown_topic','topic_mapping','duplicate_topic','duplicate_topic_member',
    'duplicate_rule','unknown_rule','empty','long_string','long_collection','unsupported_schema',
    'unsupported_content','unsupported_policy','missing_review','review_date','policy_ids','unknown_field','wrong_type',
])
def test_malformed_structures(case):
    raw = encoded(mutate(case))
    with pytest.raises(ValidationError):
        Knowledge.model_validate_json(raw)
    assert loader._validate(raw) == loader.Unavailable('invalid_resource')


@pytest.mark.parametrize('raw', [b'{', b'\xff', b'{"a":1,"a":2}', b'{"a":{"x":1,"x":2}}',
                                b'{"a":NaN}', b'x' * (MAX_RESOURCE_BYTES + 1), b'[' * 2000])
def test_bad_bytes_sanitized(raw):
    assert loader._validate(raw) == loader.Unavailable('invalid_resource')


def test_manifest_and_source_mismatch(monkeypatch):
    assert loader._validate(RAW + b' ') == loader.Unavailable('release_mismatch')
    monkeypatch.setattr(loader, 'RESOURCE_SHA256', '0' * 64)
    assert loader._validate(RAW) == loader.Unavailable('release_mismatch')
    changed = deepcopy(DATA)
    changed['source_sha256'] = '0' * 64
    raw = encoded(changed)
    monkeypatch.setattr(loader, 'RESOURCE_SHA256', sha256(raw).hexdigest())
    assert loader._validate(raw) == loader.Unavailable('release_mismatch')


def test_cached_snapshot_and_failures(monkeypatch, tmp_path):
    loader.load_knowledge.cache_clear()
    first = loader.load_knowledge()
    assert first is loader.load_knowledge()
    with pytest.raises(ValidationError):
        first.snapshot.items[0].meaning = 'changed'
    with pytest.raises(TypeError):
        first.snapshot.items[0] = first.snapshot.items[1]
    detached = first.snapshot.model_dump(mode='json')
    detached['items'][0]['meaning'] = 'changed'
    assert first.snapshot.items[0].meaning == DATA['items'][0]['meaning']
    monkeypatch.setattr(loader, 'files', lambda _: tmp_path)
    assert loader.load_knowledge() is first  # cache pins the loaded release
    loader.load_knowledge.cache_clear()
    assert loader.load_knowledge() == loader.Unavailable('missing_resource')
    assert str(tmp_path) not in repr(loader.load_knowledge())
    (tmp_path / loader.ASSET).write_bytes(b'{"secret":"do not log"')
    assert loader.load_knowledge().code == 'missing_resource'  # outcomes also pinned
    loader.load_knowledge.cache_clear()
    assert loader.load_knowledge() == loader.Unavailable('invalid_resource')
    loader.load_knowledge.cache_clear()


def test_internal_contract_compatibility():
    from app.ai.alpha_models import Q12Payload, ChangePayload, ToolResult
    from app.ai.team_analytics import TeamResult
    from app.services.team_analytics import q12_record, survey_change
    from test_team_analytics import qrow
    a, b = (q12_record(qrow(sid=n, question_id='Q06'), 600) for n in (1,2))
    change, gap = survey_change((a,b),(1,2))
    assert gap is None
    payloads = (Q12Payload(result=TeamResult('success', q12=(a,))),
                ChangePayload(result=TeamResult('success', q12=(a,b), change=change)))
    for p in payloads:
        refs = tuple(ArtifactReference(result_id='r1', reference=r.reference,
                                      coverage='complete_selection', gaps=r.gaps) for r in p.result.q12)
        request = SelectionInput(topics=('topic.development',), items=('Q06',), artifacts=refs)
        assert request.artifacts[0].reference is a.reference
    snapshot = loader._validate(RAW).snapshot
    item = snapshot.items[5]
    selected = SelectedItem(item_id='Q06', knowledge=KnowledgeReference(entry_id=item.entry_id),
                            meaning=item.meaning, need=item.need, hierarchy=item.hierarchy, limits=item.limits, artifacts=refs)
    result = SelectionOutput(status='available', items=(selected,), topic='topic.development',
                             rules=snapshot.rules, suggestions=(item.questions[0],))
    assert len(result.model_dump_json()) <= 6000
    assert result.items[0].knowledge.entry_id != a.reference.record_id
    assert 'knowledge' not in ToolResult.model_fields
    for extra in ('question','employee_narrative','actor','subject_id','grants','sql','path','metric_expression'):
        with pytest.raises(ValidationError):
            SelectionInput(topics=(), artifacts=refs, **{extra:'forbidden'})
    for bad in (Q12Reference(0,1,'Q01'), Q12Reference(1,True,'Q01'), Q12Reference(1,1,'Q00')):
        with pytest.raises(ValidationError):
            ArtifactReference(result_id='r1', reference=bad, coverage='partial')
    with pytest.raises(ValidationError):
        KnowledgeReference(entry_id=a.reference.record_id)
    with pytest.raises(ValidationError):
        SelectionInput(topics=('topic.development','topic.support'), artifacts=refs)
    with pytest.raises(ValidationError):
        SelectionInput(items=ITEMS[:4], artifacts=refs)
    for updates in ({'rules':()}, {'suggestions':('x','y','z')}, {'status':'unavailable'},
                    {'limitations':('x'*600,)*8}):
        with pytest.raises(ValidationError):
            SelectionOutput.model_validate({**result.model_dump(), **updates})


def test_isolated_source_deployment_and_optional_startup(tmp_path):
    deploy = tmp_path / 'deployment'
    # Source-tree launch convention: copy complete app package, including fixed assets.
    shutil.copytree(ROOT / 'backend/app', deploy / 'app',
                    ignore=shutil.ignore_patterns('__pycache__','*.pyc','logs'))
    assert not (deploy / 'dev').exists()
    elsewhere = tmp_path / 'other-cwd'
    elsewhere.mkdir()
    env = {**os.environ, 'PYTHONPATH':str(deploy)}
    code = '''
from pathlib import Path
from app.ai.knowledge.loader import load_knowledge
import app.ai.knowledge.loader as module
assert Path(module.__file__).is_relative_to(Path(__import__('os').environ['PYTHONPATH']))
assert load_knowledge().status == 'available'
assert load_knowledge().snapshot.knowledge_version == '1.0.0'
'''
    check = subprocess.run([sys.executable, '-c', code], cwd=elsewhere, env=env,
                           text=True, capture_output=True, timeout=30)
    assert check.returncode == 0, check.stderr
    (deploy / 'app/ai/knowledge' / loader.ASSET).unlink()
    code = '''
import sys
from app.main import create_app
assert 'app.ai.knowledge.loader' not in sys.modules
from app.config import Settings
from fastapi.testclient import TestClient
from app.ai.knowledge.loader import load_knowledge
assert load_knowledge().code == 'missing_resource'
with TestClient(create_app(Settings(database_url='postgresql+psycopg://fixture:fixture@localhost/fixture'))) as client:
    assert client.get('/health').status_code == 200
'''
    check = subprocess.run([sys.executable, '-c', code], cwd=elsewhere, env=env,
                           text=True, capture_output=True, timeout=30)
    assert check.returncode == 0, check.stderr
