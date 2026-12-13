"""Private, immutable run material and serialized operator operations."""
import csv
import fcntl
import hashlib
import json
import os
import subprocess
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
JUDGE_PROMPT_PATH = ROOT / 'docs' / 'ai' / 'evaluation' / 'judge_prompt.md'
RUNS = HERE / 'runs'
PROFILE = 'current-contract.v1'
SCORING = 'appendix-mixed-rule.v1'
EXCLUDED = {'Q49': 'approved injection fixture unavailable', 'Q50': 'approved injection fixture unavailable'}
RUBRIC = json.loads((HERE / 'rubric.json').read_text())
MATERIAL = {
    'historical-v1.csv': HERE / 'historical-v1.csv',
    'current-contract.v1.json': HERE / 'current-contract.v1.json',
    'rubric.json': HERE / 'rubric.json',
    'judge_prompt.md': JUDGE_PROMPT_PATH,
}


@dataclass(frozen=True)
class Case:
    id: str
    category: str
    actor_id: int
    employee_id: int
    question: str
    expected_behavior: str
    expected_tools: str
    known_facts: str
    check: str


def cases():
    with (HERE / 'historical-v1.csv').open(newline='', encoding='utf-8') as source:
        catalog = {}
        for row in csv.DictReader(source):
            for key in ('actor_id', 'employee_id'):
                row[key] = int(row[key])
            case = Case(**row)
            if case.id in catalog:
                raise ValueError('Duplicate case ID.')
            catalog[case.id] = case
    if list(catalog) != [f'Q{i:02}' for i in range(1, 51)]:
        raise ValueError('Unexpected historical corpus IDs.')
    return catalog


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def encoded(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True)


def read_references(directory, manifest):
    references = read(directory / 'references.json')
    if hashlib.sha256(encoded(references).encode()).hexdigest() != manifest['references_sha256']:
        raise ValueError('References changed. Start a new run.')
    return references


def write(path, value):
    # Explicit private permissions. Atomic replacement is used only to complete
    # an attempt reservation or update the derived report.
    temp = path.parent / f'.{uuid4().hex}.tmp'
    with os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w', encoding='utf-8') as out:
        out.write(encoded(value) + '\n')
        out.flush()
        os.fsync(out.fileno())
    temp.replace(path)


def fingerprint():
    def git(*args):
        return subprocess.check_output(['git', *args], cwd=ROOT).strip()

    pathspec = ('--', '.', ':(exclude)dev/personal')
    status = git('status', '--porcelain', *pathspec)
    return {
        'revision': git('rev-parse', 'HEAD').decode('ascii'), 'dirty': bool(status),
        'tracked_diff_sha256': hashlib.sha256(git('diff', '--binary', 'HEAD', *pathspec)).hexdigest(),
        'backend_diff_sha256': hashlib.sha256(
            git('diff', '--binary', 'HEAD', '--', 'backend/app', 'requirements.txt')).hexdigest(),
        'worktree_status_sha256': hashlib.sha256(status).hexdigest(),
        'materials': {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in MATERIAL.items()},
        'workflow_sha256': {file.name: hashlib.sha256(file.read_bytes()).hexdigest()
                            for file in sorted(HERE.glob('*.py'))},
    }


def create(manifest, references):
    if not subprocess.run(['git', 'check-ignore', '-q', str(RUNS / 'probe')], cwd=ROOT).returncode == 0:
        raise ValueError('The default run location must be Git-ignored.')
    if RUNS.is_symlink():
        raise ValueError('The run root must be a local directory.')
    RUNS.mkdir(mode=0o700, exist_ok=True)
    directory = RUNS / f'{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{uuid4().hex[:12]}'
    directory.mkdir(mode=0o700)
    for name in ('attempts', 'judges', 'reviews'):
        (directory / name).mkdir(mode=0o700)
    write(directory / 'manifest.json', manifest)
    write(directory / 'references.json', references)
    return directory


@contextmanager
def lock(directory):
    directory = directory.resolve()
    if directory.parent != RUNS.resolve() or not (directory / 'manifest.json').is_file():
        raise ValueError('Use a run directory created by this workflow.')
    with os.fdopen(os.open(directory / '.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), 'r+') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield directory


def selected_attempts(directory):
    recorded = {}
    for path in sorted((directory / 'attempts').glob('*.json')):
        row = read(path)
        recorded.setdefault((row['case_id'], row['repeat']), []).append(row)
    # At most one selected attempt per logical request. Later synthetic or live
    # retries can replace transient failures only, never a completed answer.
    return {key: sorted(rows, key=lambda row: row['attempt']) for key, rows in recorded.items()}


def logical_rows(directory):
    return [rows[-1] for _, rows in sorted(selected_attempts(directory).items())]
