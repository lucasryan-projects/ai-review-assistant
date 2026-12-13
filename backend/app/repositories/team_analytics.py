"""Fixed scoped statements, complete aggregates then bounded evidence; no writes."""
from sqlalchemy import text
from .demo import SCOPE, scoped, scope_params
from .analytics import ScopeDenied
from ..database import DatabaseUnavailable
from ..services.analytics import DataContractError
from ..services.team_analytics import COMPETENCIES

# The group type determines its only granting key. Extra metadata never grants access.
GROUP_SCOPE = """(g.group_type='Company'
 OR (g.group_type='Department' AND g.department_id=e.department_id)
 OR (g.group_type='Team' AND g.team_id=e.team_id)
 OR (g.group_type='Manager' AND g.manager_id=:actor_id))"""
SUBJECT = 'SELECT e.employee_id,e.team_id,e.department_id FROM public.employees e WHERE '+SCOPE
SIGNATURE = '''SELECT e.employee_id,e.team_id,e.department_id,
 (SELECT md5(COALESCE(string_agg(p.employee_id::text,',' ORDER BY p.employee_id),''))
 FROM public.employees p WHERE p.supervisor_id=:actor_id AND p.employee_id<>:actor_id
 AND p.employment_status IN :target_statuses AND p.team_id=e.team_id) AS cohort
 FROM public.employees e WHERE '''+SCOPE

REVIEW_QUERIES = {}
for competency,column in COMPETENCIES.items():
    REVIEW_QUERIES[competency] = scoped(f'''WITH subject AS ({SUBJECT}),
 members AS (SELECT e.employee_id FROM subject e UNION ALL
 SELECT p.employee_id FROM public.employees p JOIN subject e ON p.team_id=e.team_id
 WHERE p.supervisor_id=:actor_id AND p.employee_id<>:actor_id
 AND p.employee_id<>e.employee_id AND p.employment_status IN :target_statuses),
 stats AS (SELECT m.employee_id,count(r.review_id) AS total,count(r.{column}) AS valid,
 count(r.review_id) FILTER (WHERE r.{column} IS NULL) AS null,
 count(*) FILTER (WHERE r.{column} IS NOT NULL AND NOT (r.{column} BETWEEN 1 AND 5)) AS invalid,
 avg(r.{column}) AS mean FROM members m LEFT JOIN public.performance_reviews r
 ON r.employee_id=m.employee_id AND (CAST(:period AS text) IS NULL OR r.review_period=:period)
 GROUP BY m.employee_id),
 samples AS (SELECT a.* FROM subject e CROSS JOIN LATERAL (
 SELECT r.review_id AS id,r.employee_id,r.{column} AS rating,left(r.review_period,:text_limit) AS period,
 length(r.review_period)>:text_limit AS period_truncated,'subject' AS owner
 FROM public.performance_reviews r WHERE r.employee_id=e.employee_id
 AND (CAST(:period AS text) IS NULL OR r.review_period=:period)
 ORDER BY r.review_id LIMIT :samples) a
 UNION ALL SELECT a.* FROM subject e CROSS JOIN LATERAL (
 SELECT r.review_id AS id,r.employee_id,r.{column} AS rating,left(r.review_period,:text_limit) AS period,
 length(r.review_period)>:text_limit AS period_truncated,'peer' AS owner
 FROM public.performance_reviews r JOIN members m ON m.employee_id=r.employee_id
 JOIN stats s ON s.employee_id=m.employee_id AND s.valid>0
 WHERE r.employee_id<>e.employee_id AND r.{column} IS NOT NULL
 AND (CAST(:period AS text) IS NULL OR r.review_period=:period)
 ORDER BY r.employee_id,r.review_id LIMIT :samples) a)
 SELECT e.*, (SELECT count(*) FROM stats) AS member_count,
 (SELECT json_agg(s ORDER BY employee_id) FROM
 (SELECT * FROM stats ORDER BY employee_id LIMIT :members_limit) s) AS members,
 (SELECT json_agg(s ORDER BY owner,employee_id,id) FROM samples s) AS samples
 FROM subject e''')

Q12_QUERY = scoped('''SELECT e.*,a.* FROM ('''+SUBJECT+''') e LEFT JOIN LATERAL (
 SELECT r.*,g.group_type,left(g.group_name,:text_limit) AS group_name,
 s.start_date,s.end_date,left(s.reporting_period,:text_limit) AS reporting_period,
 s.eligible_employees,s.respondent_count,left(q.text,:text_limit) AS text,
 left(q.element,:text_limit) AS element,left(q.engagement_need,:text_limit) AS engagement_need,
 left(q.engagement_desc,:text_limit) AS engagement_desc,
 (length(g.group_name)>:text_limit OR length(s.reporting_period)>:text_limit
 OR length(q.text)>:text_limit OR COALESCE(length(q.element)>:text_limit,false)
 OR COALESCE(length(q.engagement_need)>:text_limit,false)
 OR COALESCE(length(q.engagement_desc)>:text_limit,false)) AS metadata_truncated
 FROM public.q12_results r JOIN public.q12_groups g ON g.group_id=r.group_id
 JOIN public.q12_surveys s ON s.survey_id=r.survey_id
 JOIN public.q12_questions q ON q.id=r.question_id
 WHERE '''+GROUP_SCOPE+''' AND r.question_id IN
 ('Q01','Q02','Q03','Q04','Q05','Q06','Q07','Q08','Q09','Q10','Q11','Q12')
 AND (CAST(:group_id AS integer) IS NULL OR r.group_id=:group_id)
 AND (CAST(:question_id AS text) IS NULL OR r.question_id=:question_id)
 AND (CAST(:survey1 AS integer) IS NULL OR r.survey_id=:survey1 OR r.survey_id=:survey2)
 ORDER BY r.survey_id,r.group_id,r.question_id LIMIT :results_limit) a ON TRUE
 ORDER BY a.survey_id,a.group_id,a.question_id''')
GROUP_CHECK = scoped('SELECT g.group_id FROM public.q12_groups g JOIN public.employees e ON TRUE WHERE '+SCOPE+' AND '+GROUP_SCOPE+' AND g.group_id=:group_id')


def retrieve(database, context, args, deadline, clock):
    b=context.budgets
    params=scope_params(context.actor,context.subject_id)
    params.update(period=getattr(args,'review_period',None),samples=b.samples,text_limit=b.text_characters,
        members_limit=b.members+1,results_limit=b.results+1,group_id=getattr(args,'group_id',None),
        question_id=getattr(args,'question_id',None),survey1=None,survey2=None)
    surveys=getattr(args,'survey_ids',())
    if surveys: params.update(survey1=surveys[0],survey2=surveys[-1])
    def check():
        if clock()>=deadline: raise TimeoutError
    with database.read() as c:
        check()
        settings=c.execute(text("""SELECT current_setting('transaction_read_only'),
current_setting('statement_timeout')::interval > interval '0 seconds' AND
current_setting('statement_timeout')::interval <= interval '2 seconds',
current_setting('lock_timeout')::interval > interval '0 seconds' AND
current_setting('lock_timeout')::interval <= interval '2 seconds'""")).one()
        if tuple(settings)!=('on',True,True): raise DatabaseUnavailable('Database unavailable')
        check()
        before=c.execute(scoped(SIGNATURE),params).mappings().first()
        if before is None: raise ScopeDenied
        if before['employee_id']!=context.subject_id: raise DataContractError('invalid_scope')
        check()
        if params['group_id'] is not None:
            if c.execute(GROUP_CHECK,params).first() is None: raise ScopeDenied
            check()
        query=REVIEW_QUERIES[args.competency] if hasattr(args,'competency') else Q12_QUERY
        rows=c.execute(query,params).mappings().all()
        check()
        after=c.execute(scoped(SIGNATURE),params).mappings().first()
        check()
        if after is None or dict(before)!=dict(after): raise ScopeDenied
        if not rows or any((r['employee_id'],r['team_id'],r['department_id']) !=
                (before['employee_id'],before['team_id'],before['department_id']) for r in rows): raise ScopeDenied
        if params['group_id'] is not None:
            if c.execute(GROUP_CHECK,params).first() is None: raise ScopeDenied
            check()
        return [dict(r) for r in rows]


def scope_binding(database, actor, subject_id, group_ids, deadline, clock):
    """Private authorization fingerprint for retained artifacts; never model evidence.

    Reuse the verified employee/cohort/group mappings. A single statement binds
    authorized member IDs and accessible group metadata without retrieving ratings.
    """
    from sqlalchemy import bindparam
    if clock() >= deadline:
        raise TimeoutError
    params = scope_params(actor, subject_id)
    params['group_ids'] = tuple(sorted(set(group_ids))) or (-1,)
    query = scoped('''SELECT s.*, (SELECT count(*) FROM public.q12_groups g
        WHERE g.group_id IN :group_ids AND ''' + GROUP_SCOPE + ''') AS group_count,
        (SELECT md5(COALESCE(string_agg(
        concat_ws(':',g.group_id,g.group_type,g.department_id,g.team_id,g.manager_id),
        ',' ORDER BY g.group_id),'')) FROM public.q12_groups g
        WHERE g.group_id IN :group_ids AND ''' + GROUP_SCOPE + ''') AS groups
        FROM (''' + SIGNATURE + ''') s JOIN public.employees e ON e.employee_id=s.employee_id
        WHERE ''' + SCOPE).bindparams(bindparam('group_ids', expanding=True))
    with database.read() as c:
        row = c.execute(query, params).mappings().first()
    if clock() >= deadline:
        raise TimeoutError
    if row is None or row['group_count'] != len(set(group_ids)):
        raise ScopeDenied
    return tuple(row[k] for k in ('employee_id','team_id','department_id','cohort','groups'))
