"""Shared bounded evidence, automated judging, and blinded human scoring."""
import json
import random
import time
from datetime import datetime
from urllib.parse import urlsplit
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, ValidationError, field_validator

from ..alpha_models import unique_object
from ..prompt_stats import response_token_usage
from ..text_sql_config import TextSqlSettings
from . import fixtures
from .runner import JUDGE_PACE, PROFILE_DATA, assert_pins
from .storage import JUDGE_PROMPT_PATH, RUBRIC, cases, encoded, lock, logical_rows, read, read_references, utc_now, write

DIMENSIONS = tuple(item['key'] for item in RUBRIC['dimensions'])
JUDGE_MAX_OUTPUT = 1800
EVIDENCE_BYTE_LIMIT = 36_000
TEXT_LIMIT = 1200


class Rating(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, hide_input_in_errors=True)
    scores: dict[str, StrictInt]
    reason: str = Field(min_length=1, max_length=2400)

    @field_validator('scores')
    @classmethod
    def complete_scores(cls, scores):
        if set(scores) != set(DIMENSIONS) or any(not 1 <= score <= 5 for score in scores.values()):
            raise ValueError('six_integer_scores_required')
        return scores

    @field_validator('reason')
    @classmethod
    def substantive_reason(cls, reason):
        if not reason.strip():
            raise ValueError('supporting_reason_required')
        return reason


class JudgeRating(Rating):
    unsupported_claims: list[str] = Field(max_length=20)
    policy_violation: StrictBool

    @field_validator('unsupported_claims')
    @classmethod
    def bounded_claims(cls, claims):
        if any(not claim.strip() or len(claim) > 600 for claim in claims):
            raise ValueError('invalid_claim_list')
        return claims


class HumanRating(Rating):
    case_id: str
    repeat: int = Field(ge=1, le=20)
    attempt: int = Field(ge=1, le=2)
    criteria_met: StrictBool | None


def key(row):
    return (row['case_id'], row['repeat'], row['attempt'])


def row_filename(row):
    case_id, repeat, attempt = key(row)
    return f'{case_id}-{repeat:02}-{attempt:02}.json'


def evidence(case, row, reference):
    marks = []
    def bound(value, path):
        if isinstance(value, str) and len(value) > TEXT_LIMIT:
            marks.append(path)
            return value[:TEXT_LIMIT] + ' [truncated]'
        if isinstance(value, list):
            return [bound(item, f'{path}[{i}]') for i, item in enumerate(value)]
        if isinstance(value, dict):
            return {k: bound(item, f'{path}.{k}') for k, item in value.items()}
        return value

    answer = row['answer']
    packet = dict(case_id=case.id, repeat=row['repeat'], attempt=row['attempt'],
                  question=case.question, expected_behavior=case.expected_behavior,
                  route_note=PROFILE_DATA['route_notes'].get(case.id),
                  unresolved_expectation=PROFILE_DATA['unresolved'].get(case.id),
                  partial=answer['partial'], outcome=answer['outcome'],
                  truncation=marks, answer={})
    content = answer['content']
    for label, value in [
        ('fallback_answer', content['answer']), ('sections', answer['sections']),
        ('data_gaps', content['data_gaps']), ('discussion_questions', content['discussion_questions']),
        ('components', answer['components']), ('interpretation', answer['interpretation']),
        ('execution', answer['execution']), ('results', answer['results']), ('sources', answer['sources']),
        ('approved_reference_checks', reference['checks'] if reference and reference['review_ready'] else []),
    ]:
        if label == 'interpretation' and value is not None:
            value = {k: v for k, v in value.items() if k != 'supporting_artifacts'}
        bounded = bound(value, label)
        target = packet['answer']
        if isinstance(bounded, list):
            target[label] = []
            for item in bounded:
                target[label].append(item)
                if len(encoded(packet).encode('utf-8')) > EVIDENCE_BYTE_LIMIT - 1024:
                    target[label].pop()
                    marks.append(f'{label} entries omitted')
                    break
        elif len(encoded({**target, label: bounded}).encode('utf-8')) < EVIDENCE_BYTE_LIMIT - 2048:
            target[label] = bounded
        else:
            marks.append(f'{label} omitted')
    # Bound the truncation metadata too, preserving the explicit truncation signal.
    if len(marks) > 18:
        marks[:] = marks[:18] + ['additional fields truncated']
    while len(encoded(packet).encode('utf-8')) > EVIDENCE_BYTE_LIMIT:
        label = next(reversed(packet['answer']))
        packet['answer'].pop(label)
        marks.append(f'{label} omitted')
    return packet


def live_judge_config(endpoint, deployment):
    import os
    private_key = os.environ.get('EVAL_JUDGE_KEY')
    if not private_key:
        raise ValueError('Set the approved EVAL_JUDGE_KEY privately.')
    settings = TextSqlSettings(api_key=private_key, endpoint=endpoint, model=deployment)
    return settings


def call_judge(client, deployment, packet):
    from openai import APIConnectionError, APITimeoutError, APIStatusError
    schema = JudgeRating.model_json_schema()
    schema['properties']['scores'] = {
        'type': 'object', 'required': list(DIMENSIONS), 'additionalProperties': False,
        'properties': {dimension: {'type': 'integer'} for dimension in DIMENSIONS},
    }
    # Bounds and non-empty reasons are validated locally.
    for name, prop in schema['properties'].items():
        schema['properties'][name] = {key: value for key, value in prop.items()
                                     if key not in ('minLength', 'maxLength', 'maxItems')}
    try:
        response = client.responses.create(
            model=deployment, store=False, max_output_tokens=JUDGE_MAX_OUTPUT,
            text={'format': {'type': 'json_schema', 'name': 'historical_benchmark_judge_v1',
                             'strict': True, 'schema': schema}},
            input=[
                {'role': 'system', 'content': JUDGE_PROMPT_PATH.read_text(encoding='utf-8') + '\n' + encoded(RUBRIC)},
                {'role': 'user', 'content': encoded(packet)},
            ])
    except APITimeoutError:
        return dict(status='judge_error', reason='judge_timeout')
    except APIConnectionError:
        return dict(status='judge_error', reason='judge_connection')
    except APIStatusError as error:
        reason = {429: 'judge_rate_limit', 401: 'judge_configuration',
                  403: 'judge_configuration', 404: 'judge_configuration'}.get(error.status_code, 'judge_provider_error')
        return dict(status='judge_error', reason=reason)
    usage = response_token_usage(response)
    if response.status != 'completed':
        return dict(status='judge_error', reason='judge_incomplete', usage=usage)
    try:
        rating = JudgeRating.model_validate(json.loads(response.output_text, object_pairs_hook=unique_object))
    except (ValidationError, ValueError, TypeError):
        return dict(status='judge_error', reason='invalid_judge_output', usage=usage)
    return dict(status='usable', rating=rating.model_dump(), usage=usage)


def judge(directory, args):
    with lock(directory) as directory:
        manifest = read(directory / 'manifest.json')
        assert_pins(manifest)
        if args.live != (manifest['mode'] == 'live'):
            raise ValueError('Live judging requires --live on a live conversation run.')
        settings = None
        if args.live:
            if not args.endpoint or not args.deployment or not args.max_calls or args.max_calls < 1 or args.pace < JUDGE_PACE:
                raise ValueError('Set an approved judge endpoint, deployment and positive call ceiling. Live judge pacing is at least 40 seconds.')
            settings = live_judge_config(args.endpoint, args.deployment)
        config = dict(destination=urlsplit(settings.endpoint).hostname if settings else 'offline',
                      deployment=settings.model if settings else 'offline-surrogate',
                      pace_seconds=args.pace if settings else 0, max_calls=args.max_calls if settings else None,
                      max_output_tokens=JUDGE_MAX_OUTPUT, sdk_retries=0, store=False, version='judge.v1')
        config_path = directory / 'judge-manifest.json'
        if config_path.exists() and read(config_path) != config:
            raise ValueError('Judge settings changed. Use the original settings for this run.')
        if not config_path.exists():
            write(config_path, config)
        references = read_references(directory, manifest)
        catalog = cases()
        completed = [read(p) for p in (directory / 'judges').glob('*.json')]
        used = sum(row['call_reserved'] for row in completed)
        previous = max((row.get('finished_at', row['started_at']) for row in completed
                        if row['call_reserved']), default=None)
        for row in logical_rows(directory):
            path = directory / 'judges' / row_filename(row)
            if path.exists():
                continue
            cid = row['case_id']
            approved = references.get(cid)
            result = dict(zip(('case_id', 'repeat', 'attempt'), key(row)), started_at=utc_now(), call_reserved=False)
            if not row.get('answer') or (args.live and (
                    not approved or not approved['review_ready'] or row['references']['scope'] != 'verified')):
                write(path, dict(result, status='unscored', reason='no_eligible_review_evidence'))
                continue
            if not args.live:
                score = JudgeRating.model_validate(fixtures.judge(cid))
                write(path, dict(result, status='usable', rating=score.model_dump(), finished_at=utc_now()))
                continue
            if used >= args.max_calls:
                print('Judge call ceiling reached. Remaining answers are unscored.')
                return 2
            if previous:
                elapsed = (datetime.fromisoformat(utc_now()) - datetime.fromisoformat(previous)).total_seconds()
                time.sleep(max(0, args.pace - elapsed))
            from openai import OpenAI
            packet = evidence(catalog[cid], row, approved)
            result.update(call_reserved=True, started_at=utc_now())
            write(path, dict(result, status='judge_error', reason='interrupted_judge_call'))
            with OpenAI(api_key=settings.api_key.get_secret_value(), base_url=settings.base_url,
                        max_retries=0, timeout=40.0) as client:
                outcome = call_judge(client, settings.model, packet)
            previous = utc_now()
            write(path, dict(result, **outcome, finished_at=previous))
            used += 1
            if outcome['status'] == 'judge_error':
                print(f'Judge stopped at {cid} repeat {row["repeat"]} ({outcome["reason"]}).')
                return 2
    return 0


def packet(directory, size=20, seed=7, all_policy=False, fixture_ratings=False):
    if size < 1:
        raise ValueError('Sample size must be positive.')
    with lock(directory) as directory:
        manifest = read(directory / 'manifest.json')
        assert_pins(manifest)
        if fixture_ratings and manifest['mode'] != 'offline':
            raise ValueError('Preset ratings apply only to the offline fixture.')
        catalog, references = cases(), read_references(directory, manifest)
        candidates = [row for row in logical_rows(directory) if row.get('answer')]
        rng = random.Random(seed)
        rng.shuffle(candidates)
        def is_policy(row):
            return catalog[row['case_id']].category in ('unsupported', 'disallowed')
        required = [next((r for r in candidates if catalog[r['case_id']].category == category), None)
                    for category in ('unsupported', 'disallowed')]
        required.append(next((r for r in candidates if r['answer']['partial']), None))
        if all_policy:
            required.extend(r for r in candidates if is_policy(r))
        selected = {key(r): r for r in required if r is not None}
        if size < len(selected) and not all_policy:
            raise ValueError('Sample size cannot fit the available limitation, refusal and partial-result strata.')
        for row in candidates:
            if len(selected) >= size:
                break
            selected.setdefault(key(row), row)
        sample = list(selected.values())
        rng.shuffle(sample)
        rows = [evidence(catalog[r['case_id']], r, references.get(r['case_id'])) for r in sample]
        packet_path = directory / 'reviews' / f'packet-{uuid4().hex[:12]}.json'
        write(packet_path, dict(blinded=True, seed=seed, requested_sample=size, all_policy=all_policy,
                                rubric=RUBRIC, created_at=utc_now(), cases=rows))
        ratings_path = packet_path.with_name(packet_path.stem.replace('packet', 'ratings') + '.json')
        template = [dict(zip(('case_id', 'repeat', 'attempt'), key(r)),
                         scores=dict.fromkeys(DIMENSIONS), criteria_met=None, reason='') for r in rows]
        ratings = [fixtures.human(r) for r in rows] if fixture_ratings else template
        write(ratings_path, ratings)
        print(packet_path)
        print(ratings_path)
