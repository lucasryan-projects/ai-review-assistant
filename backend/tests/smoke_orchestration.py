"""Opt-in real conversation/Azure integration; no writes or saved answer dumps."""
import argparse
import json
from pathlib import Path
import sys
from urllib.request import Request,urlopen
from urllib.error import HTTPError
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.config import Settings
from app.database import Database
from app.services.access import Actor
from app.ai.employee_analytics import EmployeeAnalyticsNode,AnalyticsContext,AnalyticsArgs,AnalyticsBudgets
from app.ai.team_analytics import TeamAnalyticsNode,TeamContext,ReviewArgs,Q12Args,TeamBudgets
from dataclasses import asdict
from smoke_alpha import verify_sources

CASES={
 'completion':('Summarize all-time goal status and training completion using the recorded counts and denominators.',{'employee_analytics'}),
 'review':('Compare all-time communication review ratings with authorized teammates, and find performance-review passages mentioning communication. Use no review-period filter.',{'review_comparison','evidence_search'}),
 'q12':('Discover the accessible company-wide Q01 survey records, then compare the two recorded non-overlapping survey intervals for that Company group. Use the discovered IDs and report mean and top-box changes; no official interpretation.',{'q12_results'}),
 'fixed':('Show the most recently created task records and their recorded statuses.',{'task_evidence'}),
 'filtered':('Show recorded tasks with status Complete.',{'text_sql'}),
}


def verify(db,result,subject):
    grants=frozenset({'project_tasks','employee_goals','employee_training','performance_reviews','q12_results'})
    for artifact in result['results']:
        p=artifact['payload']; selection=artifact['selection']
        if p['kind']=='employee_metric':
            independent=EmployeeAnalyticsNode(db).execute(AnalyticsContext(Actor(60,'manager'),subject,
                grants & {'project_tasks','employee_goals','employee_training'},budgets=AnalyticsBudgets(samples=4)),AnalyticsArgs(**selection))
            assert independent.status=='success'
            assert p['result']['metric']==json.loads(json.dumps(asdict(independent.metric))), 'metric_mismatch'
        elif p['kind'] in ('review_comparison','q12_records','q12_change'):
            args=ReviewArgs(selection['competency'],selection['review_period']) if p['kind']=='review_comparison' else Q12Args(selection['operation'],tuple(selection['survey_ids']),selection['group_id'],selection['question_id'])
            independent=TeamAnalyticsNode(db).execute(TeamContext(Actor(60,'manager'),subject,grants & {'performance_reviews','q12_results'},budgets=TeamBudgets(samples=4,results=12)),args)
            for key in ('review','q12','change','subject_samples','peer_samples'):
                expected=json.loads(json.dumps(asdict(independent),default=str))[key]
                assert p['result'][key]==expected, 'node_mismatch_'+key
        elif p['kind'] in ('records','passages'):
            if p['kind']=='passages':
                for record in p['records']:
                    f=record['fields']
                    if record['record_id']!=f"{f['row_id']}:{f['field']}:{f['start']}:{f['end']}":
                        parts=record['record_id'].split(':')
                        print('locator_shape:',dict(start_type=type(f['start']).__name__,end_type=type(f['end']).__name__,
                            owner_prefix_matches=record['record_id'].startswith(str(f['row_id'])+':'),
                            field_matches=len(parts)>2 and parts[-3]==f['field'],
                            numeric_offsets_match=len(parts)>2 and float(parts[-2])==f['start'] and float(parts[-1])==f['end']),flush=True)
            assert verify_sources(db,p['records'],60,subject)
    ids={r['result_id'] for r in result['results']}
    assert all(set(c['result_ids']) <= ids for c in result['components'])
    return True


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--live',action='store_true');parser.add_argument('--case',choices=CASES);parser.add_argument('--port',type=int,default=8013);parser.add_argument('--subject',type=int,default=62)
    args=parser.parse_args()
    if not args.live: parser.error('--live opts into approved bounded Azure payloads and read-only DB checks')
    db=Database(Settings.from_environment())
    try:
        for name,(question,expected) in CASES.items():
            if args.case and name!=args.case: continue
            req=Request(f'http://127.0.0.1:{args.port}/manager/reports/{args.subject}/conversation',data=json.dumps({'question':question}).encode(),headers={'X-Demo-Employee-Id':'60','Content-Type':'application/json'})
            with urlopen(req,timeout=105) as response:
                result=json.load(response); assert response.headers['Cache-Control']=='no-store'
            tools={e['tool'] for e in result['execution']}
            print('case:',name,'outcome:',result['outcome'],'tools:',sorted(tools),'operations:',[r['operation'] for r in result['results']],'payload_kinds:',[r['payload']['kind'] for r in result['results']],'results:',len(result['results']),'calls:',result['model_calls'],flush=True)
            assert result['outcome']=='supported' and expected <= tools
            assert len(result['execution'])<=6 and result['controller_turns']<=7 and result['model_calls']<=9
            if name=='completion':
                assert {'goal_status_completion','training_completion'} <= {r['operation'] for r in result['results']}
            if name=='review':
                comparison=next(r for r in result['results'] if r['tool']=='review_comparison')
                print('review_window:',comparison['selection'].get('window'),'period_filter_present:',comparison['selection']['review_period'] is not None,'subject_total:',comparison['payload']['result']['review']['subject_total'],'subject_valid:',comparison['payload']['result']['review']['subject_valid'],flush=True)
                assert comparison['selection']['competency']=='communication' and comparison['selection']['review_period'] is None
                assert comparison['payload']['result']['review']['subject_valid']>0
            if name=='q12':
                assert 'discover' in {r['operation'] for r in result['results']}
                assert any(r['payload']['kind']=='q12_change' for r in result['results'])
            assert verify(db,result,args.subject)
            print(name,'node_output_and_provenance_match:',True,flush=True)
        return 0
    except Exception as e:
        reason=None
        if isinstance(e,HTTPError):
            import re
            from app.ai.alpha import FAILURE_MESSAGES
            try:
                message=json.load(e).get('detail',{}).get('message','')
                match=re.search(r'\(([a-z_]+)\)$',message)
                if match and match[1] in FAILURE_MESSAGES: reason=match[1]
            except (ValueError,AttributeError): pass
        if isinstance(e,AssertionError) and e.args and e.args[0] in {'metric_mismatch','node_mismatch_review','node_mismatch_q12','node_mismatch_change','node_mismatch_subject_samples','node_mismatch_peer_samples'}:
            reason=e.args[0]
        site=None
        if isinstance(e,AssertionError):
            tb=e.__traceback__
            while tb.tb_next: tb=tb.tb_next
            site=f'{Path(tb.tb_frame.f_code.co_filename).name}:{tb.tb_lineno}'
        print('smoke_failed_type:',type(e).__name__,'http_status:',getattr(e,'code',None),'reason:',reason,'assertion_site:',site,'(sanitized)',flush=True)
        return 1
    finally: db.close()

if __name__=='__main__': raise SystemExit(main())
