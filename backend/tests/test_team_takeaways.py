from dataclasses import replace
from unittest.mock import Mock
import pytest

from app.ai.q12_interpretation import load_knowledge
from app.ai.task_generation import GenerationUnavailable
from app.insights.store import InsightStore
from app.insights.team import TeamScope, Selection, prepare_team, read_team, payload
from app.services.access import Actor, DemoError, unavailable
from app.services.q12_findings import analyze, statistics
from app.services.workspace import WorkspaceService

SCOPE = TeamScope(Actor(60, 'manager'), 12, 2)
GUIDES = {item.id: item for item in load_knowledge().snapshot.items}


def row(q='Q01', sid=2, gid=12, counts=(0, 0, 0, 12, 8), **overrides):
    n = sum(counts)
    data = dict(survey_id=sid, start_date=f'202{sid}-01-01', end_date=f'202{sid}-01-20',
                reporting_period=f'wave-{sid}', group_id=gid, group_type='Team' if gid == 12 else 'Company',
                question_id=q, response_count=n, mean_score=sum(i * c for i, c in enumerate(counts, 1)) / n,
                is_suppressed=True)
    data.update({f'score_{i}_count': c for i, c in enumerate(counts, 1)})
    return {**data, **overrides}


def calculate(rows):
    return analyze(rows, 2, GUIDES)


def test_relative_absolute_and_ambiguous_benchmarks():
    high = row()
    company = row(gid=1, counts=(0, 0, 0, 17, 3))
    options, _, _ = calculate([high, company])
    assert options['strengths'][0].value == .25
    assert options['strengths'][0].reference == 'inclusive company'
    assert not options['focus']
    options, _, _ = calculate([high, company, {**company, 'group_id': 2}])
    assert [c.metric for c in options['strengths']] == ['mean']
    low = row('Q04', counts=(0, 10, 10, 0, 0))
    options, _, _ = calculate([low])
    assert not options['strengths'] and not options['watch']
    assert 'specific contribution' in options['focus'][0].claims[0]


@pytest.mark.parametrize('up', [True, False])
def test_persistence_and_adjacent_change(up):
    waves = [row(sid=s, counts=(0, 0, 0, 20 - f, f)) for s, f in enumerate([0, 4, 8] if up else [8, 4, 0])]
    options, _, _ = calculate(waves)
    trend = options['watch'][0]
    assert trend.value == (.4 if up else -.4) and len(trend.sources) == 3
    assert 'last two comparisons' in trend.claims[0]
    waves[1]['question_id'] = None
    assert not calculate(waves)[0]['watch']


def test_mix_reconciliation_and_disclosure():
    divided = row(counts=(0, 10, 0, 10, 0))
    assert statistics(divided)['rates']['favorable'] == 50
    assert calculate([divided])[0]['watch'][0].metric == 'divided'
    stable = row(counts=(0, 0, 20, 0, 0))
    assert statistics(stable)['mean'] == statistics(divided)['mean']
    assert not calculate([stable])[0]['watch']
    for invalid in (dict(score_1_count=None), dict(response_count=21), dict(response_count=0)):
        assert not statistics({**divided, **invalid})['rates']
    assert statistics({**divided, 'mean_score': 4})['mean'] is None
    small = calculate([row(counts=(0, 0, 0, 2, 1))])[0]
    assert small['strengths'][0].preliminary
    assert 'value' not in payload(small)['strengths'][0]


def choose(options, instructions, model):
    result = {}
    for panel, candidates in options.items():
        c = candidates[0] if candidates else None
        result[panel] = dict(candidate_id=c['candidate_id'], metric_id=c['metric_id'],
                             supporting_candidate_id=None, narrative=c['narratives'][0]) if c else None
    return model(**result)


def test_publication_freshness_and_access(tmp_path, monkeypatch):
    repo = Mock()
    repo.team_insight_rows.return_value = [row(), row('Q04', counts=(0, 10, 10, 0, 0))]
    store = InsightStore(WorkspaceService(repo), tmp_path)
    provider = Mock()
    provider.structured.side_effect = choose
    assert read_team(store, SCOPE) is None
    status, result = prepare_team(store, SCOPE, provider)
    assert status == 'prepared' and result.focus.item == 'Q04'
    assert read_team(InsightStore(store.workspace, tmp_path), SCOPE) == result
    assert prepare_team(store, SCOPE, provider) == ('already exists', result)
    provider.structured.assert_called_once()
    path, = tmp_path.glob('*.json')
    first = path.read_bytes()

    def false_claim(*args):
        selection = choose(*args)
        selection.strengths.narrative = 'Recognition rose significantly in both periods.'
        return selection

    for error in (false_claim, GenerationUnavailable()):
        provider.structured.side_effect = error
        with pytest.raises(GenerationUnavailable):
            prepare_team(store, SCOPE, provider, True)
        assert path.read_bytes() == first and read_team(store, SCOPE) == result

    def revoke(*args):
        repo.team_insight_rows.side_effect = unavailable()
        return choose(*args)

    provider.structured.side_effect = revoke
    with pytest.raises(DemoError):
        prepare_team(store, SCOPE, provider, True)
    assert path.read_bytes() == first
    with pytest.raises(DemoError):
        read_team(store, SCOPE)
    repo.team_insight_rows.side_effect = None
    for scope in (replace(SCOPE, categories=frozenset()), replace(SCOPE, actor=Actor(69, 'employee'))):
        with pytest.raises(DemoError):
            prepare_team(store, scope, provider)
    monkeypatch.setattr('app.insights.team.VERSION', 'new')
    assert read_team(store, SCOPE) is None


def test_neutral_set_skips_provider(tmp_path):
    repo = Mock()
    neutral = [row(q, sid=s, counts=(0, 0, 10, 10, 0)) for q in GUIDES for s in (1, 2)]
    repo.team_insight_rows.return_value = neutral
    store = InsightStore(WorkspaceService(repo), tmp_path)
    provider = Mock()
    _, result = prepare_team(store, SCOPE, provider)
    assert result.method == 'rules' and all(
        getattr(result, p).state == 'no_pattern' for p in ('strengths', 'focus', 'watch'))
    provider.structured.assert_not_called()
    neutral[0]['score_1_count'] = 1
    assert read_team(store, SCOPE) is None


def test_gradual_erosion_is_distinct_from_current_high_level():
    waves = [row(sid=s, counts=(0, 0, 0, n, 100 - n)) for s, n in enumerate([10, 20, 30])]
    options, _, _ = calculate(waves)
    assert options['strengths'] and options['watch'][0].value == -.2
    assert options['watch'][0].periods == ('wave-2', 'wave-1', 'wave-0')


def test_rate_only_contrast_and_shift_with_stable_mean():
    # Both means equal 3.5. Favorable changes from 75% to 50%.
    rows = [row(sid=1, counts=(0, 5, 0, 15, 0)), row(counts=(0, 0, 10, 10, 0))]
    options, _, audit = calculate(rows)
    assert options['watch'][0].metric == 'favorable'
    assert options['watch'][0].value == -25
    assert next(iter(audit['contrasts']))['differences']['mean'] == 0


def test_mean_disagreement_and_count_shift():
    suspect = row(mean_score=2)
    options, _, _ = calculate([suspect])
    assert not options['strengths'] and not options['focus']
    options, _, _ = calculate([row(sid=1, counts=(0, 0, 0, 100, 0)), row()])
    assert options['watch'][0].preliminary
    assert 'response_count_changed_by_at_least_one_quarter' in options['watch'][0].limitations


@pytest.mark.parametrize('field,value', [
    ('candidate_id','focus.Q04.mean'),
    ('metric_id','rest-of-company'),
    ('supporting_candidate_id','strengths.Q99.mean'),
    ('narrative','Clarity of work expectations fell last year.'),
    ('narrative','Clarity of work expectations rose by 80%.'),
])
def test_mismatched_claims_fail_closed(tmp_path,field,value):
    repo = Mock()
    repo.team_insight_rows.return_value = [row()]
    store = InsightStore(WorkspaceService(repo), tmp_path)
    provider = Mock()
    def invalid(*args):
        selection = choose(*args)
        setattr(selection.strengths,field,value)
        return selection
    provider.structured.side_effect = invalid
    with pytest.raises(GenerationUnavailable):
        prepare_team(store,SCOPE,provider)
    assert read_team(store,SCOPE) is None


def test_current_manager_grant_rechecked_before_publish(tmp_path,monkeypatch):
    repo = Mock()
    repo.team_insight_rows.return_value = [row()]
    store = InsightStore(WorkspaceService(repo),tmp_path)
    provider = Mock()
    def revoke(*args):
        from app.services.access import PERSONAS
        monkeypatch.setitem(PERSONAS,60,'employee')
        return choose(*args)
    provider.structured.side_effect = revoke
    with pytest.raises(DemoError):
        prepare_team(store,SCOPE,provider)
    assert not list(tmp_path.glob('*.json'))


def test_concurrent_prepare_makes_one_call(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    repo = Mock()
    repo.team_insight_rows.return_value = [row()]
    store = InsightStore(WorkspaceService(repo),tmp_path)
    provider = Mock()
    provider.structured.side_effect = choose
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(prepare_team,store,SCOPE,provider) for _ in range(2)]
    assert sorted(f.result()[0] for f in results) == ['already exists','prepared']
    provider.structured.assert_called_once()


def test_unverified_coverage_abstains_without_claiming_no_pattern(tmp_path):
    repo = Mock()
    repo.team_insight_rows.return_value = [
        row(q, sid=s, counts=(0,0,10,10,0), score_2_count=None) for q in GUIDES for s in (1,2)]
    store = InsightStore(WorkspaceService(repo),tmp_path)
    provider = Mock()
    _, result = prepare_team(store,SCOPE,provider)
    assert result.strengths.state == result.focus.state == result.watch.state == 'insufficient'
    provider.structured.assert_not_called()


def test_low_count_flagged_item_can_be_prepared_and_read(tmp_path):
    repo = Mock()
    repo.team_insight_rows.return_value = [row(counts=(0,0,0,0,3),is_suppressed=True)]
    store = InsightStore(WorkspaceService(repo),tmp_path)
    provider = Mock()
    provider.structured.side_effect = choose
    _, result = prepare_team(store,SCOPE,provider)
    assert read_team(store,SCOPE) == result
    assert result.strengths.state == 'available'
    assert result.strengths.evidence_level == 'preliminary'
    assert result.strengths.value is None and result.strengths.label is None
    provider.structured.assert_called_once()
