"""Fixed workspace projections with repeated report or Active manager scope."""
from datetime import date, datetime
from sqlalchemy import bindparam, text
from ..workspace_models import Record, RecordBundle
from ..demo_models import EmployeeSummary
from ..services.access import ACTOR_STATUSES, require_manager, unavailable
from .demo import PROFILE, SCOPE, scoped, scope_params

PROJECTIONS = {
    'goals': ('employee_goals', 'goal_id', 'goal_description', 'complete_status', 'start_date',
              'goal_id, goal_description, start_date, end_date, complete_status, complete_desc'),
    'tasks': ('project_tasks', 'task_id', 'title', 'task_status', 'created_date',
              'task_id, title, description, created_date, due_date, complete_date, task_status, revision_count, project_id'),
    'training': ('employee_training', 'training_id', 'program_name', 'completion_status', 'assigned_date',
                 'training_id, program_name, program_category, training_type, provider, is_mandatory, assigned_date, start_date, due_date, completion_date, completion_status, estimated_hours, actual_hours, assessment_score, certification_awarded, certification_expiry, employee_feedback'),
    'reviews': ('performance_reviews', 'review_id', 'review_period', None, 'review_id',
                'review_id, review_period, task_completion_pct, goal_completion_pct, rating_overall, comments_overall, rating_work_quality, comments_work_quality, rating_time_mgmt, comments_time_mgmt, rating_comm, comments_comm, rating_adapt, comments_adapt, development_areas'),
    'self_assessments': ('self_assessments', 'assessment_id', 'review_period', None, 'submission_date',
                         'assessment_id, review_period, major_accomplishments, challenges_encountered, goal_reflections, skills_developed, areas_for_improvement, career_interests, requested_support, submission_date'),
}

ENGAGEMENT_GROUP_SCOPE = """(g.group_type='Company' OR (g.group_type='Team' AND g.team_id=e.team_id)
                OR (g.group_type='Department' AND g.department_id=e.department_id)
                OR (g.group_type='Manager' AND g.manager_id=:actor_id))"""

def scalar(value):
    return value.isoformat() if isinstance(value, (date, datetime)) else value

class WorkspaceRepository:
    def __init__(self, database):
        self.database = database

    def bundle(self, actor, subject_id):
        return self._bundle(actor, subject_id, limited=True)

    def overview_records(self, actor, subject_id):
        return self._bundle(actor, subject_id, limited=False)

    def _bundle(self, actor, subject_id, limited):
        require_manager(actor)
        if not -2147483648 <= subject_id <= 2147483647:
            raise unavailable()
        params = scope_params(actor, subject_id)
        with self.database.read() as c:
            profile = c.execute(scoped(PROFILE + ' WHERE ' + SCOPE), params).mappings().first()
            if profile is None:
                raise unavailable()
            records, counts, gaps = [], {}, []
            for category, (table, key, title, status, ordering, columns) in PROJECTIONS.items():
                if not limited and category == 'self_assessments':
                    continue
                source = f' FROM public.{table} r JOIN public.employees e ON e.employee_id=r.employee_id WHERE {SCOPE}'
                counts[category] = c.execute(scoped('SELECT count(*)' + source), params).scalar_one()
                projection = ', '.join('r.' + col.strip() for col in columns.split(','))
                limit = ' LIMIT 200' if limited else ''
                rows = c.execute(scoped('SELECT ' + projection + source + f' ORDER BY r.{ordering} DESC NULLS LAST, r.{key} DESC' + limit), params).mappings().all()
                for row in rows:
                    value = row[ordering]
                    records.append(Record(record_id=f'{table}:{row[key]}', category=category,
                        title=str(row[title]), status=row[status] if status else None,
                        date=scalar(value) if isinstance(value, (date, datetime)) else None,
                        fields={k:scalar(v) for k,v in row.items()}))
                if counts[category] > len(rows):
                    gaps.append(f'{category}: showing at most 200 of {counts[category]} records, ordered by source date or review ID.')
            gaps += ['Goal end dates are planned dates, not confirmed completion times.',
                'Review periods are source labels; no chronology or comparable trend is inferred.',
                'Email, peer feedback and manager notes are not retrieved by this workspace.']
            return RecordBundle(employee=EmployeeSummary(**profile), records=records, counts=counts, gaps=gaps)

    def _engagement_scope(self, actor, subject_id):
        require_manager(actor)
        if subject_id is not None and not -2147483648 <= subject_id <= 2147483647:
            raise unavailable()
        # The dashboard uses the manager's own organizational context. Keep the
        # existing employee-context contract for conversation and legacy callers.
        if subject_id is None:
            params = dict(actor_id=actor.employee_id, subject_id=actor.employee_id,
                          actor_statuses=ACTOR_STATUSES)
            predicate = 'e.employee_id=:actor_id AND e.employment_status IN :actor_statuses'
            def statement(sql):
                return text(sql).bindparams(bindparam('actor_statuses', expanding=True))
        else:
            params = scope_params(actor, subject_id)
            predicate = SCOPE
            statement = scoped
        return statement, predicate, params

    def engagement_scope(self, actor, subject_id):
        """Current organization and permitted group bindings for presentation cache reuse."""
        statement, predicate, params = self._engagement_scope(actor, subject_id)
        with self.database.read() as c:
            rows = c.execute(statement('''SELECT e.team_id, e.department_id, g.group_id, g.group_type
                FROM public.employees e LEFT JOIN public.q12_groups g ON ''' + ENGAGEMENT_GROUP_SCOPE
                + ' WHERE ' + predicate + ' ORDER BY g.group_id'), params).all()
        if not rows:
            raise unavailable()
        return tuple(rows)

    def engagement(self, actor, subject_id=None):
        statement, predicate, params = self._engagement_scope(actor, subject_id)
        with self.database.read() as c:
            if not c.execute(statement(PROFILE + ' WHERE ' + predicate), params).mappings().first():
                raise unavailable()
            # Company and context employee's department/team, plus actor manager group.
            # Location groups have no location key in the source schema and are excluded.
            rows = c.execute(statement('''SELECT g.group_id,g.group_name,g.group_type,
                s.survey_id,s.reporting_period,s.respondent_count AS survey_respondent_count,
                s.start_date AS survey_start_date,s.end_date AS survey_end_date,
                r.question_id,q.text,q.engagement_need,
                r.mean_score,r.top_box_pct,r.benchmark_pct,r.response_count,
                r.score_1_count,r.score_2_count,r.score_3_count,r.score_4_count,r.score_5_count,r.is_suppressed
                FROM public.q12_results r JOIN public.q12_groups g ON g.group_id=r.group_id
                JOIN public.q12_surveys s ON s.survey_id=r.survey_id
                JOIN public.q12_questions q ON q.id=r.question_id
                JOIN public.employees e ON e.employee_id=:subject_id
                WHERE ''' + predicate + " AND r.question_id<>'Q00' AND " + ENGAGEMENT_GROUP_SCOPE
                + ' ORDER BY s.start_date DESC,g.group_id,r.question_id LIMIT 2401'), params).mappings().all()
            groups, surveys, results = {}, {}, {}
            for row in rows[:2400]:
                gid, sid = row['group_id'], row['survey_id']
                groups[gid] = {k:row[k] for k in ('group_id','group_name','group_type')}
                surveys[sid] = dict(survey_id=sid, reporting_period=row['reporting_period'],
                                    respondent_count=row['survey_respondent_count'],
                                    start_date=row['survey_start_date'], end_date=row['survey_end_date'])
                result = results.setdefault((gid,sid), {'group_id':gid,'survey_id':sid,'items':[]})
                result['items'].append({k:v for k,v in row.items() if k not in ('group_id','group_name','group_type','survey_id','reporting_period','survey_respondent_count','survey_start_date','survey_end_date')})
            return dict(groups=list(groups.values()),surveys=list(surveys.values()),results=list(results.values()),
                scope_note='Recorded group context, never an individual performance measure. Stored suppression flags are shown without hiding results (DEC-023). Benchmarks are synthetic.',
                truncated=len(rows)>2400)

    def team_group_ids(self, actor, subject_id):
        """Include mapped groups with no results when testing uniqueness."""
        require_manager(actor)
        with self.database.read() as c:
            return list(c.execute(scoped("""SELECT g.group_id FROM public.employees e
                JOIN public.q12_groups g ON g.group_type='Team' AND g.team_id=e.team_id
                WHERE """ + SCOPE + ' ORDER BY g.group_id'), scope_params(actor, subject_id)).scalars())

    def require_report(self, actor, subject_id):
        require_manager(actor)
        if not -2147483648 <= subject_id <= 2147483647:
            raise unavailable()
        with self.database.read() as connection:
            if not connection.execute(scoped('SELECT 1 FROM public.employees e WHERE ' + SCOPE),
                                      scope_params(actor, subject_id)).first():
                raise unavailable()

    def preparation_rows(self, actor, subject_id, selection):
        """Only the fields used by the selected definition."""
        require_manager(actor)
        queries = {
            'completed_task': ('project_tasks', 'task_id, title, task_status, complete_date AS recorded',
                               "AND r.task_status='Complete' AND r.complete_date IS NOT NULL "
                               "ORDER BY complete_date DESC, task_id DESC LIMIT 1"),
            'open_task': ('project_tasks', 'task_id, title, task_status, created_date AS recorded',
                          "AND r.task_status IN ('Not Started','In Progress','Suspended') "
                          "ORDER BY created_date DESC, task_id DESC LIMIT 1"),
            'support_request': ('self_assessments', 'assessment_id, requested_support, review_period, submission_date',
                                "AND NULLIF(trim(r.requested_support),'') IS NOT NULL "
                                "ORDER BY submission_date DESC, assessment_id DESC LIMIT 1"),
        }
        table, columns, criteria = queries[selection]
        if not -2147483648 <= subject_id <= 2147483647:
            raise unavailable()
        params = scope_params(actor, subject_id)
        # One snapshot distinguishes an empty evidence selection from loss of
        # the reporting relationship, even during a concurrent reassignment.
        statement = (f'SELECT evidence.* FROM public.employees e LEFT JOIN LATERAL '
                     f'(SELECT true AS has_record, {columns} FROM public.{table} r '
                     f'WHERE r.employee_id=e.employee_id {criteria}) evidence ON true WHERE {SCOPE}')
        with self.database.read() as connection:
            rows = connection.execute(scoped(statement), params).mappings().all()
        if not rows:
            raise unavailable()
        return rows if rows[0]['has_record'] else []

    def team_insight_rows(self, actor, group_id, survey_id):
        """One snapshot. Keep calendar gaps and ambiguous comparator mappings visible."""
        require_manager(actor)
        if any(abs(key) > 2147483647 for key in (group_id, survey_id)):
            raise unavailable()
        query = text("""
            WITH scope AS (
                SELECT t.group_id, t.team_id, org.department_id, selected.start_date AS cutoff
                FROM public.employees e
                JOIN public.q12_groups t ON t.group_type='Team' AND t.team_id=e.team_id
                LEFT JOIN public.teams org ON org.team_id=t.team_id AND org.department_id=e.department_id
                JOIN public.q12_surveys selected ON selected.survey_id=:survey
                WHERE e.employee_id=:actor AND e.employment_status IN :statuses AND t.group_id=:team
                  AND EXISTS (SELECT 1 FROM public.q12_results r WHERE r.group_id=t.group_id
                              AND r.survey_id=selected.survey_id AND r.question_id ~ '^Q(0[1-9]|1[0-2])$')
            )
            SELECT s.survey_id,s.start_date,s.end_date,s.reporting_period,g.group_id,g.group_type,
                   scope.team_id,scope.department_id,r.question_id,r.mean_score,r.response_count,
                   r.score_1_count,r.score_2_count,r.score_3_count,r.score_4_count,r.score_5_count,
                   r.is_suppressed
            FROM scope JOIN public.q12_surveys s ON s.start_date <= scope.cutoff
            JOIN public.q12_groups g ON g.group_id=scope.group_id OR g.group_type='Company'
                OR (g.group_type='Department' AND g.department_id=scope.department_id)
            LEFT JOIN public.q12_results r ON r.survey_id=s.survey_id AND r.group_id=g.group_id
                AND (s.survey_id=:survey OR s.end_date < scope.cutoff)
                AND r.question_id ~ '^Q(0[1-9]|1[0-2])$'
            ORDER BY s.start_date,s.survey_id,g.group_id,r.question_id
        """).bindparams(bindparam('statuses', expanding=True))
        with self.database.read() as c:
            rows = c.execute(query, dict(actor=actor.employee_id, statuses=ACTOR_STATUSES,
                                         team=group_id, survey=survey_id)).mappings().all()
        if not rows:
            raise unavailable()
        return [{k: scalar(v) for k, v in row.items()} for row in rows]
