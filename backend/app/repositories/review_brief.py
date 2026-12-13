"""Read only the current report's profile and allowlisted source projections."""
import re

from ..brief_models import Source
from ..services.access import Actor, DemoError, require_manager, unavailable
from .demo import PROFILE, PROFILE_FROM, SCOPE, scoped, scope_params
from .narratives import read_passage
from .team_analytics import GROUP_SCOPE
from .workspace import PROJECTIONS, WorkspaceRepository


Q12_KEY = re.compile(r'q12_results:survey=([0-9]{1,10}):group=([0-9]{1,10}):question=(Q0[1-9]|Q1[0-2])')
Q12_DETAIL = scoped('''SELECT g.group_id, g.group_name, g.group_type, s.survey_id,
    s.reporting_period AS wave, q.text AS question, r.mean_score, r.top_box_pct
    FROM public.q12_results r JOIN public.q12_groups g ON g.group_id=r.group_id
    JOIN public.q12_surveys s ON s.survey_id=r.survey_id
    JOIN public.q12_questions q ON q.id=r.question_id
    JOIN public.employees e ON e.employee_id=:subject_id
    WHERE r.survey_id=:survey_id AND r.group_id=:group_id AND r.question_id=:question
    AND ''' + GROUP_SCOPE + ' AND ' + SCOPE)


# Only facts used in the employee overview are added to source inspection.
PROFILE_FACTS = scoped("""SELECT e.employee_id, e.employee_fname || ' ' || e.employee_lname AS display_name,
    e.hire_date::date AS hire_date, e.role_start_date::date AS role_start_date,
    p.position_id, p.position_title, d.department_id, d.department_name, t.team_id, t.team_name
    """ + PROFILE_FROM + ' WHERE ' + SCOPE)
ORG_FACTS = {
    'positions': ('position_id', 'position_title'),
    'departments': ('department_id', 'department_name'),
    'teams': ('team_id', 'team_name'),
}
METRIC_FIELDS = {
    'goals': ('start_date', 'end_date'),
    'training': ('assigned_date', 'completion_date'),
    'tasks': ('due_date', 'complete_date'),
    'reviews': ('rating_overall', 'rating_work_quality', 'rating_time_mgmt', 'rating_comm', 'rating_adapt'),
}


class BriefRepository:
    def __init__(self, workspace: WorkspaceRepository):
        self.workspace = workspace

    def profile(self, actor: Actor, employee_id: int) -> str:
        require_manager(actor)
        if actor.role != 'manager':
            raise DemoError(403, 'demo_access_denied', 'Select a Manager persona.')
        if not -2147483648 <= employee_id <= 2147483647:
            raise unavailable()
        with self.workspace.database.read() as connection:
            row = connection.execute(scoped(PROFILE + ' WHERE ' + SCOPE),
                                     scope_params(actor, employee_id)).mappings().first()
        if row is None:
            raise unavailable()
        return row['display_name']

    def profile_facts(self, actor, employee_id):
        with self.workspace.database.read() as connection:
            row = connection.execute(PROFILE_FACTS, scope_params(actor, employee_id)).mappings().first()
        if row is None:
            raise unavailable()
        return dict(row)

    def detail(self, actor: Actor, employee_id: int, source: Source, profile: str) -> dict:
        if source.category == 'profile' and not source.locator:
            facts = self.profile_facts(actor, employee_id)
            if source.record_id == f'employees:{employee_id}':
                return {key: facts[key] for key in ('employee_id', 'display_name', 'hire_date', 'role_start_date')}
            for table, (key, label) in ORG_FACTS.items():
                if facts[key] is not None and source.record_id == f'{table}:{facts[key]}':
                    return {key: facts[key], label: facts[label]}
            raise unavailable()
        if source.category == 'q12_results' and not source.locator:
            match = Q12_KEY.fullmatch(source.record_id)
            if not match or max(int(match[1]), int(match[2])) > 2147483647:
                raise unavailable()
            params = dict(scope_params(actor, employee_id), survey_id=int(match[1]),
                          group_id=int(match[2]), question=match[3])
            with self.workspace.database.read() as connection:
                row = connection.execute(Q12_DETAIL, params).mappings().first()
            if row is None:
                raise unavailable()
            return dict(row)

        projection = PROJECTIONS.get(source.category)
        if source.locator:
            loc = source.locator
            return {'passage': read_passage(self.workspace.database, actor, employee_id,
                    projection[0] if projection else source.category, source.record_id,
                    loc.field, loc.start, loc.end)}
        if not projection:
            raise unavailable()
        table, key, title, status, ordering, _ = projection
        prefix, _, value = source.record_id.partition(':')
        if prefix != table or not value.isascii() or not value.isdecimal() or len(value) > 10 or int(value) > 2147483647:
            raise unavailable()
        fields = [title, *METRIC_FIELDS.get(source.category, ())]
        if status:
            fields.append(status)
        if ordering != key:
            fields.append(ordering)
        selected = ', '.join('r.' + col for col in dict.fromkeys(fields))
        sql = (f'SELECT {selected} FROM public.{table} r JOIN public.employees e ON e.employee_id=r.employee_id '
               f'WHERE {SCOPE} AND r.{key}=:source_key')
        with self.workspace.database.read() as connection:
            row = connection.execute(scoped(sql), dict(scope_params(actor, employee_id), source_key=int(value))).mappings().first()
        if row is None:
            raise unavailable()
        return dict(row)
