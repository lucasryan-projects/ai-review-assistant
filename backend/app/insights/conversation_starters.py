"""Prepare a pair of employee questions from scoped task records."""
import re

from pydantic import BaseModel, ConfigDict, Field

from .contracts import Definition, Evidence

MAX_TITLE_LENGTH = 120
MAX_QUESTION_LENGTH = 220
QUESTION_FORMS = {
    'accomplishment': (
        'What should I acknowledge about the work on “{title}”?',
        'What could I ask about the work that went into “{title}”?',
        'What could we learn from the work on “{title}”?',
    ),
    'next_step': (
        'What next step could I discuss for “{title}”?',
        'What could I ask about moving “{title}” forward?',
        'What should I ask to understand the current status of “{title}”?',
    ),
}


def _question_options(angle: str, title: str) -> list[str]:
    return [form.format(title=title) for form in QUESTION_FORMS[angle]]


class Starter(BaseModel):
    model_config = ConfigDict(extra='forbid')
    question: str = Field(min_length=1, max_length=MAX_QUESTION_LENGTH)
    record_id: str


class QuestionPair(BaseModel):
    model_config = ConfigDict(extra='forbid')
    accomplishment: Starter
    next_step: Starter

    @classmethod
    def provider_schema(cls, fields):
        properties = {}
        for angle, record in fields.items():
            properties[angle] = {
                'type': 'object',
                'properties': {
                    'question': {'type': 'string', 'enum': _question_options(angle, record['title'])},
                    'record_id': {'type': 'string', 'enum': [record['record_id']]},
                },
                'required': ['question', 'record_id'],
                'additionalProperties': False,
            }
        return {'type': 'object', 'properties': properties, 'required': list(properties),
                'additionalProperties': False}


class StarterQuestions(BaseModel):
    questions: tuple[str, str] | tuple[None, None]


def _evidence(workspace, scope) -> Evidence | None:
    display = {}
    references = []
    for angle, selection in (('accomplishment', 'completed_task'), ('next_step', 'open_task')):
        rows = workspace.preparation_rows(scope, selection)
        if not rows:
            return None
        row = rows[0]
        title = row['title'].strip()
        if (not title or len(title) > MAX_TITLE_LENGTH or
                re.search(r'[\x00-\x1f\x7f\u2028\u2029“”?!]', title)):
            return None
        recorded = row['recorded'].isoformat()
        task_id = row['task_id']
        display[angle] = dict(record_id=f'project_tasks:{task_id}', title=title, status=row['task_status'])
        references.append(dict(table='project_tasks', task_id=task_id, recorded_on=recorded,
                               date_field='complete_date' if selection == 'completed_task' else 'created_date'))
    if (references[0]['task_id'] == references[1]['task_id'] or
            _normalized(display['accomplishment']['title']) == _normalized(display['next_step']['title'])):
        return None
    return Evidence(context={'version': 1}, period=' / '.join(ref['recorded_on'] for ref in references),
                    source='Project tasks', display=display, references=references)


def _normalized(text: str) -> str:
    return ' '.join(text.casefold().split())


def _valid_pair(evidence: Evidence, serialized: str) -> bool:
    try:
        pair = QuestionPair.model_validate_json(serialized)
    except ValueError:
        return False
    for angle in QUESTION_FORMS:
        starter = getattr(pair, angle)
        record = evidence.display[angle]
        if starter.record_id != record['record_id']:
            return False
        if starter.question not in _question_options(angle, record['title']):
            return False
    return _normalized(pair.accomplishment.question) != _normalized(pair.next_step.question)


CONVERSATION_STARTERS = Definition(
    key='conversation-starters', method='model', category='project_tasks', evidence=_evidence,
    validate=_valid_pair,
    objective='Select two distinct, concise questions a manager can send to a review preparation assistant.',
    instructions=(
        'For each angle, choose the most useful neutral, open-ended question from its response schema '
        'options. Copy the entire question and its matching record_id verbatim. Choose complementary '
        'angles: a documented accomplishment and an open task for next-step or development discussion. '
        'Do not presume a cause, outcome, shortcoming, or support request. A trend requires comparable '
        'records; these task records do not support a trend. Do not use personal or excluded information, '
        'attribute engagement responses to anyone, rate or rank employees, or advise an employment decision.'
    ),
)


def generate_starters(provider, definition, evidence):
    pair = provider.structured(evidence.display, f'{definition.objective} {definition.instructions}', QuestionPair)
    return pair.model_dump_json()


def read_starters(store, scope) -> StarterQuestions:
    record = store.read(CONVERSATION_STARTERS, scope)
    if record is None:
        return StarterQuestions(questions=(None, None))
    pair = QuestionPair.model_validate_json(record.narrative)
    return StarterQuestions(questions=(pair.accomplishment.question, pair.next_step.question))
