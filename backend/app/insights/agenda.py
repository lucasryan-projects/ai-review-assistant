"""Evidence-bound wording for the manager's conversation agenda."""
from functools import partial
import re

from .contracts import Definition, Evidence


def selected_record(workspace, scope, selection):
    rows = workspace.preparation_rows(scope, selection)
    if not rows:
        return None
    row = rows[0]
    if selection == 'support_request':
        request = row['requested_support'].strip()
        if request.casefold().rstrip('.!') in {'', 'none', 'n/a', 'no support needed', 'no support requested'}:
            return None
        return Evidence(context={'assessment_id': row['assessment_id']}, period=row['review_period'],
                        source='Self-assessment', display={'request': request},
                        references=[dict(table='self_assessments', assessment_id=row['assessment_id'],
                                         field='requested_support', submission_date=row['submission_date'].isoformat())])
    title = row['title'].strip()
    if not title:
        return None
    return Evidence(context={'task_id': row['task_id']}, period=row['recorded'].isoformat(),
                    source=f"Task · {row['task_status']}", display={'title': title, 'status': row['task_status']},
                    references=[dict(table='project_tasks', task_id=row['task_id'])])


# Match an unquoted description to the action and object in the source. Keep
# qualifiers, negations and word order; only the leading action can be reworded.
ACTION_WORDS = {
    'prepare': ('preparing', 'preparation for'),
    'validate': ('validating', 'checking'),
    'review': ('reviewing',),
    'update': ('updating',),
    'document': ('documenting',),
    'test': ('testing',),
    'draft': ('drafting',),
}


def grounded_topic(title, topic, allow_subject):
    core = title.partition(': ')[0].strip().casefold()
    action, _, subject = core.partition(' ')
    forms = {core}
    if subject and action in ACTION_WORDS:
        subjects = {subject}
        if not subject.startswith(('the ', 'a ', 'an ')):
            subjects.add('the ' + subject)
        for obj in subjects:
            forms.update(f'{word} {obj}' for word in (action, *ACTION_WORDS[action]))
        if allow_subject:
            forms.update(subjects)
    return topic.casefold() in forms


def valid_task(patterns, summaries, allow_subject, evidence, narrative):
    title = evidence.display['title']
    status = evidence.display['status']
    if any(narrative == pattern.format(title=name, status=status)
           for name in (title, title.partition(': ')[0]) for pattern in patterns):
        return True
    for pattern in summaries:
        before, after = pattern.replace('{status}', status).split('{topic}')
        match = re.fullmatch(re.escape(before) + r'([^\n.!?]{1,140})' + re.escape(after), narrative)
        if match and (before or narrative[0].isupper()) and grounded_topic(title, match[1], allow_subject):
            return True
    return False


def task_input(evidence):
    return {'title': evidence.display['title'].partition(': ')[0].strip(), 'status': evidence.display['status']}


def task_definition(key, selection, objective, patterns, summaries):
    allow_subject = selection == 'open_task'
    action_forms = '; '.join(f'{action}: {", ".join(words)}' for action, words in ACTION_WORDS.items())
    return Definition(key=key, method='model', category='project_tasks', objective=objective,
                      instructions=('Write for a manager speaking to the employee. Prefer a short, unquoted '
                                    'description over the formal document title. Choose one sentence form: '
                                    + ' OR '.join(summaries) + '. Use the supplied task name for {topic}. '
                                    'Capitalize the beginning of a sentence. For a specific object, insert "the" '
                                    'before the entire object, keeping all its words and qualifiers in order. '
                                    'You can rephrase the opening action using these equivalents: '
                                    + action_forms + '. '
                                    + ('Prefer just the object as the discussion topic when the opening action '
                                       'is in that list. ' if allow_subject else 'Keep the completed action. ')
                                    + 'Copy {status} exactly where shown. Only if a summary would be unclear, '
                                    'use the quoted title in one of these forms: ' + ' OR '.join(patterns)),
                      evidence=partial(selected_record, selection=selection),
                      validate=partial(valid_task, patterns, summaries, allow_subject), model_input=task_input)


HEADLINE = task_definition('agenda-headline', 'open_task', 'Set a short, actionable discussion agenda.',
                           ('This conversation: agree on the next step for “{title}”.',
                            'This conversation: discuss what “{title}” needs next.'),
                           ('This conversation: agree on the next step for {topic}.',
                            'This conversation: discuss what {topic} needs next.'))
PRAISE = task_definition('agenda-praise', 'completed_task', 'Acknowledge one documented contribution.',
                        ('Recognize the completion of “{title}”.', 'Acknowledge the work to complete “{title}”.'),
                        ('Acknowledge the work that went into {topic}.', 'Give credit for {topic}.'))
FIX = task_definition('agenda-fix', 'open_task', 'Discuss an open task without inferring a blocker.',
                      ('“{title}” is marked {status}. Discuss the next step together.',
                       '“{title}” is marked {status}. Ask what support would help.'),
                      ('{topic} is marked {status}. Discuss the next step together.',
                       'Ask what would help with {topic}, currently marked {status}.'))


def valid_support(evidence, narrative):
    request = evidence.display['request']
    return narrative == f'“{request}”' or (
        request.startswith('I would like ') and narrative == 'Requested ' + request.removeprefix('I would like '))


SUPPORT = Definition(key='agenda-support', method='model', category='self_assessments',
                     objective='Identify the specific support the employee requested.',
                     instructions=('If the field does not document a specific employee request, return "Unavailable". '
                                   'If request begins with "I would like ", replace exactly that prefix with '
                                   '"Requested ". Otherwise quote the entire request verbatim in curly double '
                                   'quotation marks. Keep all remaining wording and punctuation.'),
                     evidence=partial(selected_record, selection='support_request'), validate=valid_support)
AGENDA = (HEADLINE, PRAISE, FIX, SUPPORT)
