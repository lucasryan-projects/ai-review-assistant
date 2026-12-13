"""Opt-in TASK-117 live API smoke; prints metadata only, no answer/source dumps."""
import argparse
import json
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from app.config import Settings
from app.database import Database
from app.services.access import Actor
from app.ai.team_analytics import TeamAnalyticsNode, TeamContext, Q12Args, TeamBudgets
from smoke_orchestration import verify


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--live',action='store_true')
    parser.add_argument('--port',type=int,default=8013)
    parser.add_argument('--api-prefix',default='')
    parser.add_argument('--q12-context',action=argparse.BooleanOptionalAction,default=True)
    parser.add_argument('--case', choices=('item','discover_item','preparation','mixed','completion'))
    args=parser.parse_args()
    if not args.live: parser.error('--live required for approved Azure processing')
    db=Database(Settings.from_environment())
    try:
        context=TeamContext(Actor(60,'manager'),62,frozenset({'q12_results'}),budgets=TeamBudgets(results=12))
        discovered=TeamAnalyticsNode(db).execute(context,Q12Args('discover',question_id='Q04'))
        rows=[r for r in discovered.q12 if r.group_type=='Company']
        assert rows,'company_selector_unavailable'
        ref=rows[0].reference
        cases=[('item',f'Explain recorded Q04 for survey {ref.survey_id}, group {ref.group_id}, as synthetic group context. Retrieve the recorded item and use the available Q12 interpretation guidance. What does it mean, and what can it not establish about this employee?'),
            ('discover_item',"Find the accessible Company-group Q04 survey results. Discover the available selectors, retrieve the recorded results, and explain what Q04 means using the Q12 interpretation guidance. Identify the survey period, separate recorded values from interpretation, and explain what these group results cannot tell us about the selected employee."),
            ('preparation','What development or support needs has this employee raised in their reviews or self-assessments, and what constructive questions should I bring to our next conversation?'),
            ('mixed',f'Find review or self-assessment passages mentioning development, learning or support. Connect that written context carefully to recorded synthetic Company Q06, Q11 and Q12 for survey {ref.survey_id}, group {ref.group_id}, using development interpretation guidance. Retrieve those actual items. Keep facts, interpretation and unknowns separate.'),
            ('completion','What is the all-time training status completion percentage and its recorded denominator?')]
        failed=False
        for name,question in cases:
            if args.case and name != args.case: continue
            try:
                req=Request(f'http://127.0.0.1:{args.port}{args.api_prefix}/manager/reports/62/conversation',data=json.dumps({'question':question,'q12_context':args.q12_context}).encode(),headers={'X-Demo-Employee-Id':'60','Content-Type':'application/json'})
                with urlopen(req,timeout=105) as response: result=json.load(response)
                verify(db,result,62)
                p=result.get('interpretation')
                print(name,dict(outcome=result['outcome'],calls=result['model_calls'],tools=[r['tool'] for r in result['results']],operations=[r['operation'] for r in result['results']],q12_counts=[len(r['payload']['result']['q12']) for r in result['results'] if r['tool']=='q12_results'],guidance_status=p['status'] if p else None,entries=p['entries'] if p else [],passages=sum(len(r['payload']['records']) for r in result['results'] if r['payload']['kind']=='passages'),independent_check=True),flush=True)
                if name=='discover_item' and args.q12_context: assert {'discover','retrieve'} <= {r['operation'] for r in result['results']}, 'retrieval_not_completed'
                if name!='completion' and args.q12_context: assert p and p['status'] in ('available','partial'),'guidance_not_supplied'
                else:
                    assert not p
                    if name=='completion': assert all(r['tool']!='q12_results' for r in result['results'])
                if name in ('mixed','preparation'): assert any(r['payload']['kind']=='passages' and r['payload']['records'] for r in result['results']), 'passage_not_returned'
            except Exception as error:
                code=None
                if isinstance(error,HTTPError):
                    try:
                        message=json.load(error).get('detail',{}).get('message','')
                        import re
                        match=re.search(r'\(([a-z_]+)\)$',message)
                        code=match[1] if match else None
                    except Exception: pass
                print(name,'failed',type(error).__name__,getattr(error,'code',None),code,flush=True)
                failed=True
        return int(failed)
    finally: db.close()

if __name__=='__main__': raise SystemExit(main())
