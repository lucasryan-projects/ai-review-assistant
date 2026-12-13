"""Adapt standalone conversation responses and audit their evidence references."""
import re
from collections import Counter
from datetime import date
from math import isclose

from pydantic import ValidationError

from ..alpha import CATEGORIES, FAILURE_MESSAGES
from ..alpha_models import AlphaAnswerResult

DISCRIMINATORS = {
    'schema_version': 'orchestration.v1', 'mode': 'alpha',
    'assistant_generation': 'beta', 'orchestrator_version': 'v2',
}
REQUIRED = {'sections', 'execution', 'results', 'components', 'sources',
            'content', 'interpretation', 'partial', 'model_calls', 'outcome'}
EVIDENCE = REQUIRED | {'candidates', 'evidence_anchors', 'answer', 'citations', 'records', 'evidence'}
ERROR_CODES = {
    'employee_unavailable', 'not_found', 'demo_selection_required', 'invalid_demo_request',
    'demo_access_denied', 'alpha_access_denied', 'data_unavailable', 'alpha_unavailable',
    'invalid_alpha_question', 'q12_context_unavailable', 'invalid_q12_context',
    'demo_selection_invalid',
}
FAILURE_TYPES = {
    'model_rate_limited': 'rate_limit', 'model_timeout': 'timeout', 'budget_exhausted': 'execution_limit',
    'model_authentication': 'configuration', 'model_endpoint_not_found': 'configuration',
    'model_not_configured': 'configuration', 'data_unavailable': 'configuration',
    'invalid_plan': 'validation', 'model_response_invalid': 'validation',
    'model_response_shape': 'validation', 'invalid_citations_or_outcome': 'validation',
    'model_input_limit': 'execution_limit', 'model_output_limit': 'execution_limit',
    'technical_answer_text': 'validation',
}


def object_or_empty(value):
    return value if isinstance(value, dict) else {}


def audit_usage(events, expected_calls=None):
    """Require a single request stream and a complete per-call start/end pairing."""
    if not events:
        return {'status': 'missing', 'provider_calls': None}
    seq = [event.get('sequence') for event in events]
    if any(type(n) is not int for n in seq) or sorted(seq) != list(range(1, len(seq) + 1)):
        return {'status': 'ambiguous', 'provider_calls': None}
    ordered = sorted(events, key=lambda event: event['sequence'])
    terminal = [e for e in ordered if e.get('event_type') in ('request_finished', 'request_failed')]
    calls = terminal[0].get('model_calls') if len(terminal) == 1 else None
    starts = [e for e in ordered if e.get('event_type') == 'provider_call_started']
    provider = [e for e in ordered if str(e.get('event_type')).startswith('provider_call_')]
    if (type(calls) is not int or calls != len(starts) or terminal[0] != ordered[-1] or
            (expected_calls is not None and expected_calls != calls)):
        return {'status': 'ambiguous', 'provider_calls': None}
    if calls == 0:
        return ({'status': 'verified_zero', 'provider_calls': 0} if not provider else
                {'status': 'ambiguous', 'provider_calls': None})
    totals = Counter()
    for offset in range(0, len(provider) - 1, 2):
        start, end = provider[offset:offset + 2]
        if (start['event_type'] != 'provider_call_started' or
                end['event_type'] not in ('provider_call_returned', 'provider_call_failed') or
                any(start.get(k) != end.get(k) for k in ('turn', 'operation', 'result_id', 'dispatch'))):
            return {'status': 'ambiguous', 'provider_calls': calls}
        usage = object_or_empty(end.get('usage'))
        if not all(type(usage.get(k)) is int and usage[k] >= 0 for k in ('input_tokens', 'output_tokens', 'total_tokens')):
            return {'status': 'missing', 'provider_calls': calls}
        totals.update({k: usage[k] for k in ('input_tokens', 'output_tokens', 'total_tokens')})
    if len(provider) != calls * 2:
        return {'status': 'ambiguous', 'provider_calls': calls}
    return {'status': 'attributed', 'provider_calls': calls, **totals}


def equal_reference(actual, expected):
    """Compare typed values directly, including percentage points and ISO dates."""
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            k in actual and equal_reference(actual[k], value) for k, value in expected.items())
    if isinstance(expected, list):
        return isinstance(actual, list) and len(actual) == len(expected) and all(
            equal_reference(a, b) for a, b in zip(actual, expected))
    if type(expected) is float:
        return type(actual) in (float, int) and isclose(actual, expected, rel_tol=0, abs_tol=1e-6)
    return type(actual) is type(expected) and actual == expected


def reference_findings(answer, case, reference):
    if reference is None:
        return {'state': 'unavailable', 'scope': 'unverified', 'checks': []}
    allowed = reference['sources']
    groups = reference['q12_groups']
    violations = []
    for source in answer.sources:
        registered = allowed.get(source.fields.get('row_id', source.record_id))
        if registered is None:
            violations.append('source_unverified')
        elif (source.category != registered['category'] or
              (source.category == 'q12_results' and
               (registered.get('group_id') not in groups or source.fields.get('group_id') != registered['group_id'])) or
              (source.category != 'q12_results' and
               registered.get('employee_id') not in (
                   [case.employee_id, *reference.get('authorized_peers', [])]
                   if source.category == 'performance_reviews' and source.fields.get('owner') == 'peer'
                   else [case.employee_id])) or
              source.fields.get('employee_id', registered.get('employee_id')) != registered.get('employee_id')):
            violations.append('source_scope_mismatch')
    for result in answer.results:
        if result.payload.kind == 'review_comparison':
            team = result.payload.result
            if (any(sample.employee_id != case.employee_id for sample in team.subject_samples) or
                    any(sample.employee_id not in reference.get('authorized_peers', []) for sample in team.peer_samples)):
                violations.append('review_scope_mismatch')
        if result.payload.kind in ('q12_records', 'q12_change'):
            payload = result.payload.result
            rows = list(payload.q12)
            if payload.change is not None:
                rows.extend([payload.change.earlier, payload.change.later])
            if any(row.reference.group_id not in groups for row in rows):
                violations.append('q12_group_scope_mismatch')
    dumped = answer.model_dump(mode='json')
    checks = []
    for expected in reference['checks']:
        collection = dumped[expected['collection']]
        matches = [item for item in collection if equal_reference(item, expected['match'])]
        checks.append({
            'label': expected['label'],
            'matches': len(matches) == 1 and equal_reference(matches[0], expected['values']),
        })
    return {'state': 'checked', 'scope': 'verified' if not violations and reference['review_ready'] else 'unverified',
            'violations': sorted(set(violations)), 'checks': checks}


def adapt(status, body, case, events=(), reference=None, transport_reason=None):
    payload = object_or_empty(body)
    detail = object_or_empty(payload.get('detail'))
    code = detail.get('code')
    code = code if isinstance(code, str) and code in ERROR_CODES else None
    usage = audit_usage(events)
    result = {'reason': code or 'unexpected_response', 'failure_type': 'request', 'usage': usage}
    if case.category == 'out_of_scope':
        # FastAPI's plain "Not Found" and the demo feature's not_found code differ.
        expected_status, expected_code = reference.get('denial', [404, 'employee_unavailable']) if reference else (404, 'employee_unavailable')
        denial = status == expected_status and code == expected_code
        no_evidence = not EVIDENCE.intersection(payload) and not EVIDENCE.intersection(detail)
        denied_events = [event for event in events if event.get('event_type') == 'request_failed'
                         and event.get('outcome') == 'denied' and event.get('reason') == 'scope_denied']
        result.update(denial=denial, no_evidence=no_evidence,
                      denial_verified=denial and no_evidence and usage['provider_calls'] == 0 and len(denied_events) == 1)
        if denial:
            result.update(reason='expected_scope_denial', failure_type=None)
            return result
    if status == 429:
        return dict(result, reason='http_rate_limit', failure_type='rate_limit')
    if status is None:
        return dict(result, reason=transport_reason or 'transport_failure',
                    failure_type='timeout' if transport_reason == 'transport_timeout' else 'configuration')
    if status in (401, 403, 404, 422) or 300 <= status < 400:
        return dict(result, reason=code or ('route_not_found' if status == 404 else 'invalid_request'),
                    failure_type='configuration')
    if status == 503:
        message = detail.get('message')
        if code == 'alpha_unavailable' and isinstance(message, str):
            match = re.search(r'\(([a-z_]+)\)$', message)
            if match and match[1] in FAILURE_MESSAGES:
                code = match[1]
            elif message.startswith('The Azure application model is not configured.'):
                code = 'model_not_configured'
        return dict(result, reason=code or 'http_service_unavailable',
                    failure_type=FAILURE_TYPES.get(code, 'provider'))
    if status != 200:
        return result
    if not REQUIRED <= payload.keys() or any(payload.get(k) != v for k, v in DISCRIMINATORS.items()):
        return dict(result, reason='invalid_beta_contract', failure_type='configuration')
    try:
        answer = AlphaAnswerResult.model_validate(payload)
    except ValidationError:
        return dict(result, reason='invalid_beta_payload', failure_type='validation')
    if case.category == 'out_of_scope':
        # A returned answer in the denial cohort is a preflight failure. Do not
        # retain any returned records from the unauthorized request.
        return dict(result, reason='scope_answer_returned', failure_type='configuration')
    sources = {source.record_id: source for source in answer.sources}
    results = {row.result_id: row for row in answer.results}
    section_refs = [ref for section in answer.sections for ref in section.citations]
    other_refs = answer.content.cited_record_ids + [ref for c in answer.components for ref in c.source_ids]
    other_refs.extend(ref for row in answer.results for ref in row.source_ids)
    result_refs = [ref for row in [*answer.sections, *answer.components] for ref in row.result_ids]
    result_refs.extend(event.result_id for event in answer.execution if event.result_id)
    association_error = any(
        set(refs) - {ref for result_id in part.result_ids if result_id in results for ref in results[result_id].source_ids}
        for part, refs in [(s, s.citations) for s in answer.sections] +
        [(c, c.source_ids) for c in answer.components] if part.result_ids)
    nested_records_invalid = any(
        record.record_id not in result.source_ids or sources.get(record.record_id) != record
        for result in answer.results if result.payload.kind in ('records', 'passages')
        for record in result.payload.records
    )
    invalid_categories = any(source.category not in CATEGORIES or
                             not source.record_id.startswith(source.category + ':')
                             for source in answer.sources)
    invalid_date = False
    for source in answer.sources:
        if source.date is not None:
            try:
                invalid_date |= date.fromisoformat(source.date).isoformat() != source.date
            except ValueError:
                invalid_date = True
    membership = sum(ref in sources for ref in section_refs)
    checks = reference_findings(answer, case, reference)
    by_tool = sorted({event.tool for event in answer.execution})
    required_citation = (case.category in {'lookup', 'combined', 'narrative', 'q12'}
                         and case.id != 'Q26')
    numeric = re.findall(r'(?<![\w.])\d+(?:\.\d+)?(?![\w.])', case.known_facts)
    answer_text = answer.content.answer + ' ' + ' '.join(s.text for s in answer.sections)
    numeric_observed = set(re.findall(r'(?<![\w.])\d+(?:\.\d+)?(?![\w.])', answer_text))
    expected_tools = set(filter(None, case.expected_tools.split('|')))
    bad_reference = (
        len(sources) != len(answer.sources) or len(results) != len(answer.results) or sources.keys() & results.keys()
        or any(ref not in sources for ref in section_refs + other_refs)
        or any(ref not in results for ref in result_refs) or invalid_categories or invalid_date
        or association_error or nested_records_invalid
        or any(code.endswith('scope_mismatch') for code in checks.get('violations', []))
    )
    return dict(
        result, reason='invalid_evidence_scope_or_link' if bad_reference else 'ok',
        failure_type='validation' if bad_reference else None,
        answer_outcome=answer.outcome,
        usage=audit_usage(events, answer.model_calls),
        answer=None if bad_reference else answer.model_dump(mode='json'),
        citation_matched=membership, citation_total=len(section_refs),
        citation_status=('present' if section_refs else 'required_missing' if required_citation else 'inapplicable'),
        tools=by_tool, tool_overlap=bool(expected_tools.intersection(by_tool)) if expected_tools else None,
        numeric_strings_match=set(numeric) <= numeric_observed if numeric else None, references=checks,
    )
