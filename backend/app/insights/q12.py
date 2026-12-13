"""A single finding across scored Q01–Q12 items in the latest eligible team wave."""
import re
from .contracts import Definition, Evidence
from ..services.workspace import ENGAGEMENT_CATEGORIES

QUESTIONS = {qid for _, _, ids in ENGAGEMENT_CATEGORIES for qid in ids}
TOPICS = dict(zip(sorted(QUESTIONS), (
    'clearer expectations', 'better access to materials', 'more opportunities to use your strengths',
    'meaningful recognition', 'more support at work', 'support for development',
    'more opportunities to share ideas', 'a clearer connection to the team’s purpose',
    'support for quality work', 'stronger working relationships', 'feedback on progress',
    'more opportunities to learn',
), strict=True))


def evidence(workspace, scope):
    bundle = workspace.engagement(scope.actor, scope.subject_id)
    teams = [g for g in bundle.groups if g.group_type == 'Team']
    if len(teams) != 1 or bundle.truncated:
        return None
    team = teams[0]
    if workspace.repository.team_group_ids(scope.actor, scope.subject_id) != [team.group_id]:
        return None
    results = [r for r in bundle.results if r.group_id == team.group_id]
    wave_ids = {r.survey_id for r in results}
    waves = [s for s in bundle.surveys if s.survey_id in wave_ids]
    if len(waves) != len(results) or not waves or any(
            not s.start_date or not s.end_date or s.end_date < s.start_date for s in waves):
        return None
    waves.sort(key=lambda s: s.start_date, reverse=True)
    wave = waves[0]
    if not wave.reporting_period.strip() or any(s.end_date >= wave.start_date for s in waves[1:]):
        return None
    scored = sorted((i for r in results if r.survey_id == wave.survey_id for i in r.items
                     if i.question_id in QUESTIONS and i.mean_score is not None),
                    key=lambda i: (i.mean_score, i.question_id))
    if not scored or any(not 1 <= i.mean_score <= 5 for i in scored):
        return None
    item = scored[0]
    topic = TOPICS[item.question_id]
    rank = 'was tied for the lowest' if sum(i.mean_score == item.mean_score for i in scored) > 1 else 'had the lowest'
    finding = f'{item.question_id} {rank} team mean among {len(scored)} scored items.'
    return Evidence(context=dict(group_id=team.group_id, survey_id=wave.survey_id),
                    period=wave.reporting_period, source=f'{team.group_name} · Team Q12',
                    display=dict(value=item.mean_score, label=f'{item.question_id} team mean',
                                 finding=finding, topic=topic, item=item.text),
                    references=[dict(table='q12_results', survey_id=wave.survey_id,
                                     group_id=team.group_id, question_id=i.question_id)
                                for i in scored])


# A bounded grammar allows original combinations while ruling out new factual clauses.
OPENINGS = ('What would', 'What could')
ENDINGS = ('on your next project', 'in a typical week', 'in your day-to-day work',
           'when we next meet', 'during our next team meeting')


def valid(e, narrative):
    opening = '|'.join(OPENINGS)
    ending = '|'.join(ENDINGS)
    topic = re.escape(e.display['topic'])
    return bool(re.fullmatch(re.escape(e.display['finding']) +
                rf' (?:{opening}) {topic} (?:look|sound) like (?:{ending})\?', narrative))


Q12 = Definition(
    key='team-q12', method='model', category='q12_results',
    objective='Connect one team-level observation to an open question for the review.',
    instructions=('Return the supplied finding verbatim, a space, then compose one concrete question. '
                  'Use exactly this grammar, replacing bracketed choices and TOPIC: '
                  f'[{" | ".join(OPENINGS)}] TOPIC [look | sound] like [{" | ".join(ENDINGS)}]? '
                  'Use the supplied topic verbatim. Select phrasing suited to the item.'),
    evidence=evidence, validate=valid)
