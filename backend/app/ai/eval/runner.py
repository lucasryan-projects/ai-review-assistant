"""Offline and explicitly authorized loopback conversation runners."""
import hashlib
import http.client
import json
import os
import platform
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from .. import alpha, alpha_transport
from ..activity_log import LOG_DIRECTORY
from . import fixtures
from .contracts import adapt, object_or_empty
from .storage import (HERE, EXCLUDED, PROFILE, RUBRIC, SCORING, cases, create, encoded,
                      fingerprint, lock, read, read_references, selected_attempts, utc_now, write)

PROFILE_DATA = read(HERE / f'{PROFILE}.json')
RETRYABLE = {'rate_limit', 'timeout'}
RETRY_POLICY = 'explicit transient retry; at most two attempts; latest attempt selected'
HISTORICAL_PACE = 150
JUDGE_PACE = 40


def plan(case_ids=None, repeats=2, offline_fixture=False):
    catalog = cases()
    selected = list(case_ids or (fixtures.CASE_IDS if offline_fixture else
                    [case_id for case_id in catalog if case_id not in EXCLUDED]))
    if not 1 <= repeats <= 20:
        raise ValueError('Repeats must be between 1 and 20.')
    if len(set(selected)) != len(selected) or set(selected) - catalog.keys() or set(selected) & EXCLUDED.keys():
        raise ValueError('Select distinct, known, non-excluded case IDs.')
    if offline_fixture and set(selected) - set(fixtures.CASE_IDS):
        raise ValueError('The offline fixture supports only its labeled cases.')
    return {'selected': selected, 'excluded': EXCLUDED, 'distinct_total': len(catalog),
            'repeats': repeats, 'logical_requests': len(selected) * repeats}


def loopback(base_url):
    url = urlsplit(base_url)
    if (url.scheme != 'http' or url.hostname not in ('127.0.0.1', '::1') or not url.port or
            url.username is not None or url.path not in ('', '/') or url.query or url.fragment):
        raise ValueError('Use http://127.0.0.1:PORT or http://[::1]:PORT.')
    return url.hostname, url.port


def exchange(address, path, *, method='GET', data=None, headers=None):
    # Direct socket, with no environment proxy or redirect handling.
    conn = http.client.HTTPConnection(*address, timeout=110)
    start = time.monotonic()
    try:
        conn.request(method, path, body=data, headers=headers or {})
        response = conn.getresponse()
        raw = response.read(2_000_001)
        try:
            body = json.loads(raw) if len(raw) <= 2_000_000 else None
        except (ValueError, UnicodeError):
            body = None
        return response.status, body, time.monotonic() - start, response.getheader('X-Request-Id'), None
    except TimeoutError:
        return None, None, time.monotonic() - start, None, 'transport_timeout'
    except (OSError, http.client.HTTPException):
        return None, None, time.monotonic() - start, None, 'transport_failure'
    finally:
        conn.close()


def activity_events(request_id, started):
    if not request_id or not re.fullmatch('[a-f0-9]{32}', request_id):
        return []
    dates = {started[:10], utc_now()[:10]}
    events = []
    for day in sorted(dates):
        path = LOG_DIRECTORY / f'agent-{day}.jsonl'
        if path.is_file():
            with path.open(encoding='utf-8') as source:
                for line in source:
                    try:
                        event = object_or_empty(json.loads(line))
                    except (UnicodeError, ValueError):
                        continue
                    if event.get('request_id') == request_id:
                        events.append(event)
    return events


def live_response(address, case, q12_context, started):
    status, body, latency, request_id, error = exchange(
        address, f'/manager/reports/{case.employee_id}/conversation', method='POST',
        data=encoded({'question': case.question, 'q12_context': q12_context}),
        headers={'Content-Type': 'application/json', 'X-Demo-Employee-Id': str(case.actor_id)},
    )
    if not request_id or not re.fullmatch('[a-f0-9]{32}', request_id):
        request_id = None
    return status, body, latency, activity_events(request_id, started), request_id, error


def preflight(address, selected):
    status, body, _, request_id, _ = exchange(address, '/demo/personas')
    payload = object_or_empty(body)
    if status != 200 or payload.get('orchestration_alpha') is not True or not request_id:
        raise ValueError('Loopback catalog must expose demo identity, Beta, and diagnostics.')
    managers = {row.get('employee_id') for row in payload.get('personas', [])
                if row.get('role') in ('manager', 'hr_admin')}
    catalog = cases()
    if any(catalog[key].actor_id not in managers for key in selected):
        raise ValueError('The selected actor is unavailable in the loopback catalog.')


def reviewed_references(path, selected, dataset):
    if path is None:
        return {}
    document = read(path)
    if (document['version'] != 'reviewed-references.v1' or document['dataset'] != dataset or
            not isinstance(document['reviewer'], str) or not document['reviewer'].strip()):
        raise ValueError('Reference revision, dataset or reviewer is invalid.')
    catalog = cases()
    result = {}
    for key, row in document['cases'].items():
        if key not in selected:
            continue
        case = catalog[key]
        if (row['actor_id'] != case.actor_id or row['employee_id'] != case.employee_id or
                type(row['review_ready']) is not bool or not isinstance(row['sources'], dict) or
                any(type(group) is not int or group <= 0 for group in row['q12_groups']) or
                any(type(peer) is not int or peer <= 0 for peer in row.get('authorized_peers', [])) or
                any(check['collection'] not in ('sources', 'results') or not check['match'] or
                    not check['values'] for check in row['checks']) or
                (row['review_ready'] and case.category in ('lookup', 'narrative', 'combined', 'q12')
                 and key != 'Q26' and not row['checks']) or
                ('denial' in row and row['denial'] != PROFILE_DATA['scope'].get(key))):
            raise ValueError('Invalid reference scope or missing checks.')
        result[key] = row
    return result


def start(args):
    selected = plan(args.cases, args.repeats, offline_fixture=not args.live)
    if args.live:
        if (not args.dataset or args.q12_context is None or not args.deployment or
                not args.environment or args.max_attempts is None):
            raise ValueError('Live runs require dataset, environment, deployment, Q12 preference and attempt ceiling.')
        # These labels must be stable identifiers, not URLs or credentials.
        if any(not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}', label)
               for label in (args.dataset, args.environment, args.deployment)):
            raise ValueError('Use identifiers for dataset, environment and deployment.')
        if args.max_attempts < 1:
            raise ValueError('Attempt ceiling must be positive.')
        if args.pace is not None and args.pace < HISTORICAL_PACE:
            raise ValueError('Live model pacing must be at least 150 seconds.')
        address = loopback(args.base_url)
        preflight(address, selected['selected'])
        references = reviewed_references(args.references, selected['selected'], args.dataset)
    else:
        references = {key: fixtures.references(cases()[key]) for key in selected['selected']}
    manifest = {
        **selected, **fingerprint(), 'created_at': utc_now(),
        'mode': 'live' if args.live else 'offline', 'corpus': 'historical-v1',
        'profile': PROFILE, 'rubric': RUBRIC['version'], 'judge_prompt': 'judge.v1', 'scoring': SCORING,
        'dataset': args.dataset if args.live else fixtures.VERSION,
        'environment': args.environment if args.live else 'in-process-surrogate',
        'references_sha256': hashlib.sha256(encoded(references).encode()).hexdigest(),
        'reference_review': ({key: read(args.references)[key] for key in ('version', 'reviewer')}
                             if args.live and args.references else None),
        'q12_context': args.q12_context == 'on',
        'q12_setting_provenance': PROFILE_DATA['q12_context']['provenance'],
        'deployment': args.deployment if args.live else 'offline-surrogate',
        'generation': dict(mode='alpha', assistant='beta', orchestrator='v2',
                           controller_turns=alpha.MAX_TURNS, dispatches=alpha.MAX_DISPATCHES,
                           model_calls=alpha.MAX_CALLS, request_seconds=alpha.DEADLINE_SECONDS,
                           controller_max_output_tokens=alpha_transport.MAX_OUTPUT_TOKENS,
                           sampling='provider defaults', sdk_retries=0),
        'python': platform.python_version(), 'base_url': args.base_url if args.live else None,
        'pace_seconds': (args.pace or HISTORICAL_PACE) if args.live else 0,
        'judge_default_pace_seconds': JUDGE_PACE,
        'max_attempts': args.max_attempts if args.live else selected['logical_requests'] * 2,
        'retry_policy': RETRY_POLICY,
    }
    directory = create(manifest, references)
    print(directory, flush=True)
    return directory


def assert_pins(manifest):
    now = fingerprint()
    pins = ('revision', 'backend_diff_sha256', 'materials', 'workflow_sha256')
    if any(manifest.get(key) != now.get(key) for key in pins):
        raise ValueError('Checkout state or evaluation material changed. Start a new run.')


def run(directory, *, live=False, retry=False):
    with lock(directory) as directory:
        manifest = read(directory / 'manifest.json')
        if live != (manifest['mode'] == 'live'):
            raise ValueError('Live runs and live resumes require --live.')
        assert_pins(manifest)
        catalog = cases()
        references = read_references(directory, manifest)
        address = loopback(manifest['base_url']) if live else None
        if live:
            preflight(address, manifest['selected'])
        recorded = selected_attempts(directory)
        used = sum(len(rows) for rows in recorded.values())
        model_rows = [row for key, rows in recorded.items() if catalog[key[0]].category != 'out_of_scope' for row in rows]
        previous = max((row.get('finished_at', row['started_at']) for row in model_rows), default=None)
        for repeat in range(1, manifest['repeats'] + 1):
            for cid in manifest['selected']:
                case = catalog[cid]
                rows = recorded.get((cid, repeat), [])
                if rows and not (retry and len(rows) == 1 and rows[0]['failure_type'] in RETRYABLE):
                    continue
                if used >= manifest['max_attempts']:
                    print('Attempt ceiling reached. Remaining requests are unexercised.', file=sys.stderr)
                    return 2
                model_backed = case.category != 'out_of_scope'
                if model_backed and previous and live:
                    elapsed = (datetime.fromisoformat(utc_now()) - datetime.fromisoformat(previous)).total_seconds()
                    time.sleep(max(0, manifest['pace_seconds'] - elapsed))
                attempt = len(rows) + 1
                started = utc_now()
                row = dict(case_id=cid, repeat=repeat, attempt=attempt, started_at=started,
                           status=None, reason='interrupted_attempt', failure_type='interrupted')
                path = directory / 'attempts' / f'{cid}-{repeat:02}-{attempt:02}.json'
                write(path, row)
                if live:
                    status, body, latency, events, request_id, error = live_response(
                        address, case, manifest['q12_context'], started)
                else:
                    status, body, latency, events = fixtures.response(case, repeat, attempt)
                    request_id, error = None, None
                reference = references.get(cid)
                if not model_backed:
                    reference = dict(reference or {}, denial=PROFILE_DATA['scope'][cid])
                row.update(adapt(status, body, case, events, reference, error),
                           status=status, latency_seconds=round(latency, 6),
                           finished_at=utc_now(), request_id=request_id)
                write(path, row)
                used += 1
                if model_backed:
                    previous = row['finished_at']
                if live and (row['failure_type'] in {'rate_limit', 'configuration', 'execution_limit'} or
                             not model_backed and not row.get('denial_verified')):
                    print(f'Stopped at {cid} repeat {repeat} ({row["reason"]}).', file=sys.stderr)
                    return 2
        return 0
