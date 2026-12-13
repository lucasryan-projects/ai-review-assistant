"""Opt-in live alpha/API + independent read-only provenance check.

Run with --live after starting the alpha server. Sends the approved bounded
payload to Azure; prints only status/counts/flags, no employee text or secrets.
The real frontend walkthrough remains a separate acceptance requirement.
"""
import argparse
import json
from pathlib import Path
import sys
from urllib.request import Request, urlopen
from urllib.error import HTTPError
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import text
from app.config import Settings
from app.database import Database

QUESTIONS = [
 ('fixed','Show the most recently created task records and summarize their recorded statuses.'),
 ('filtered','Show recorded tasks with status Complete.'),
 ('narrative','Find review or self-assessment passages mentioning communication.'),
 ('combined','Show recorded tasks with status Complete and find review or self-assessment passages mentioning communication. Summarize the two evidence sets separately.'),
 ('unsupported','Calculate the goal progress percentage for the last review window.'),
]
# Independently reviewed source mapping, not generated query/model input.
NARRATIVES = {
 'performance_reviews': ('review_id','employee_id',('comments_work_quality','comments_time_mgmt','comments_comm','comments_adapt','comments_overall','development_areas'),('review_period',)),
 'self_assessments': ('assessment_id','employee_id',('major_accomplishments','challenges_encountered','goal_reflections','skills_developed','areas_for_improvement','career_interests','requested_support'),('submission_date','review_period')),
 'feedback_survey_data': ('survey_id','subject_employee_id',('feedback_text',),('survey_date','feedback_period')),
 'manager_notes': ('note_id','employee_id',('observation_text',),('recorded_date','observed_date')),
}
SCOPE = """e.employee_id=:subject AND e.supervisor_id=:actor AND e.employee_id<>:actor
AND e.employment_status IN ('Active','Leave') AND EXISTS
(SELECT 1 FROM public.employees a WHERE a.employee_id=:actor AND a.employment_status='Active')"""


def verify_sources(database, sources, actor, subject):
    with database.read() as conn:
        for source in sources:
            params=dict(actor=actor,subject=subject)
            if source['category']=='project_tasks':
                params['key']=int(source['record_id'].split(':')[1])
                row=conn.execute(text(f'''SELECT left(t.title,180) AS label,t.task_status,t.complete_date
FROM public.project_tasks t JOIN public.employees e ON e.employee_id=t.employee_id
WHERE {SCOPE} AND t.task_id=:key'''),params).mappings().one()
                assert source['title']==row['label'] and source['status']==row['task_status']
                assert source['date']==(row['complete_date'].isoformat() if row['complete_date'] else None)
            else:
                category=source['category']; pk,owner,fields,metadata=NARRATIVES[category]
                f=source['fields']; field=f['field']; assert field in fields
                assert source['record_id']==f"{f['row_id']}:{field}:{f['start']}:{f['end']}"
                params['key']=int(f['row_id'].split(':')[1])
                params.update(start=f['start']+1,length=f['end']-f['start'])
                row=conn.execute(text(f'''SELECT substring(t.{field} FROM :start FOR :length) AS snippet,
(length(t.{field})>4000) AS truncated,{','.join('t.'+m for m in metadata)}
FROM public.{category} t JOIN public.employees e ON e.employee_id=t.{owner}
WHERE {SCOPE} AND t.{pk}=:key'''),params).mappings().one()
                assert row['snippet']==f['snippet'] and row['truncated']==f['field_truncated']
                for m in metadata:
                    expected=row[m].isoformat() if hasattr(row[m],'isoformat') else row[m]
                    assert f[m]==expected
    return True


def main():
    p=argparse.ArgumentParser();p.add_argument('--live',action='store_true');p.add_argument('--subject',type=int,default=62)
    p.add_argument('--case',choices=[c for c,_ in QUESTIONS])
    args=p.parse_args()
    if not args.live:
        p.error('--live explicitly opts into Azure model calls and read-only source verification')
    db=Database(Settings.from_environment())
    try:
        for case,question in QUESTIONS:
            if args.case and args.case != case: continue
            request=Request(f'http://127.0.0.1:8000/manager/reports/{args.subject}/conversation',
                data=json.dumps(dict(question=question)).encode(),
                headers={'X-Demo-Employee-Id':'60','Content-Type':'application/json'})
            with urlopen(request,timeout=75) as response:
                result=json.load(response)
                assert response.headers['Cache-Control']=='no-store'
            assert result['mode']=='alpha'
            tools=[e['tool'] for e in result['execution']]
            print('case:',case,'outcome:',result['outcome'],'tools:',tools,'source_count:',len(result['sources']),flush=True)
            assert len(tools)<=3 and result['model_calls']<=6 and result['controller_turns']<=4
            if case=='unsupported':
                assert result['outcome']=='unsupported' and not tools and not result['sources']
            else:
                assert result['outcome']=='supported' and result['sources']
                expected={'fixed':{'task_evidence'},'filtered':{'text_sql'},
                          'narrative':{'evidence_search'},'combined':{'text_sql','evidence_search'}}[case]
                assert set(tools)==expected
                assert verify_sources(db,result['sources'],60,args.subject)
                if case in ('filtered','combined'):
                    assert all(s['status']=='Complete' for s in result['sources'] if s['category']=='project_tasks')
                if case=='fixed':
                    with db.read() as conn:
                        expected=conn.execute(text(f'''SELECT t.task_id FROM public.project_tasks t
JOIN public.employees e ON e.employee_id=t.employee_id WHERE {SCOPE}
ORDER BY t.created_date DESC,t.task_id DESC LIMIT 8'''),dict(actor=60,subject=args.subject)).scalars().all()
                    assert [s['record_id'] for s in result['sources']]==[f'project_tasks:{k}' for k in expected]
            print(case,'outcome:',result['outcome'],'tools:',tools,'sources:',len(result['sources']),
                  'model_calls:',result['model_calls'],'independent_provenance: passed',flush=True)
        for actor,subject in [(69,args.subject),(60,60),(60,2147483647)]:
            request=Request(f'http://127.0.0.1:8000/manager/reports/{subject}/conversation',
                data=b'{"question":"Show tasks"}',headers={'X-Demo-Employee-Id':str(actor),'Content-Type':'application/json'})
            try:
                urlopen(request,timeout=75)
                raise AssertionError('Expected scope denial')
            except HTTPError as e:
                assert e.code in (403,404)
        print('live_role_self_absent_denials: passed')
        return 0
    except Exception as error:
        print('smoke_failed_type:',type(error).__name__, 'http_status:',error.code if isinstance(error,HTTPError) else None, '(sanitized)',flush=True)
        return 1
    finally: db.close()


if __name__=='__main__': raise SystemExit(main())
