"""Explicit opt-in read-only live smoke. Prints counts/flags, never records/secrets."""
import logging
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import text
from app.config import Settings, ConfigurationError
from app.database import Database, DatabaseUnavailable
from app.ai.team_analytics import TeamAnalyticsNode,TeamContext,ReviewArgs,Q12Args
from app.services.access import Actor
from app.services.team_analytics import COMPETENCIES,rounded
from statistics import mean,median,pstdev


def main():
    logging.disable(logging.CRITICAL)
    db=None
    try:
        db=Database(Settings.from_environment())
        with db.read() as c:
            # Selected mappings, nullability, keys and checks. Catalog text stays local.
            expected={
                'employees':{'employee_id':('integer','NO'),'team_id':('integer','YES'),'department_id':('integer','YES'),'supervisor_id':('integer','NO'),'employment_status':('text','NO')},
                'performance_reviews':{'review_id':('integer','NO'),'employee_id':('integer','NO'),'review_period':('text','NO'),**{v:('double precision','YES') for v in COMPETENCIES.values()}},
                'q12_results':{'survey_id':('integer','NO'),'group_id':('integer','NO'),'question_id':('text','NO'),'response_count':('integer','YES'),'is_suppressed':('boolean','NO'),**{k:('double precision','YES') for k in ('mean_score','top_box_pct','benchmark_pct')},**{f'score_{i}_count':('integer','YES') for i in range(1,6)}},
                'q12_groups':{'group_id':('integer','NO'),'group_type':('text','NO'),'group_name':('text','NO'),**{k:('integer','YES') for k in ('team_id','department_id','manager_id')}},
                'q12_surveys':{'survey_id':('integer','NO'),'start_date':('date','NO'),'end_date':('date','NO'),'reporting_period':('text','NO'),'eligible_employees':('integer','NO'),'respondent_count':('integer','NO')},
                'q12_questions':{'id':('text','NO'),'text':('text','NO'),**{k:('text','YES') for k in ('element','engagement_need','engagement_desc')}}}
            for table,columns in expected.items():
                actual={n:(t,z) for n,t,z in c.execute(text("SELECT column_name,data_type,is_nullable FROM information_schema.columns WHERE table_schema='public' AND table_name=:t"),{'t':table})}
                assert columns.items() <= actual.items()
                constraints=c.execute(text('SELECT contype,pg_get_constraintdef(oid) FROM pg_catalog.pg_constraint WHERE conrelid=CAST(:t AS regclass)'),{'t':'public.'+table}).all()
                assert any(k=='p' for k,d in constraints)
                if table=='q12_results':
                    assert ('p','PRIMARY KEY (survey_id, group_id, question_id)') in constraints
                    assert sum(k=='f' for k,d in constraints)==3
                if table=='performance_reviews':
                    assert ('p','PRIMARY KEY (review_id)') in constraints
                    assert all(any(k=='c' and col in d and '>= (1)' in d and '<= (5)' in d for k,d in constraints) for col in COMPETENCIES.values())
            assert tuple(c.execute(text("SELECT current_setting('transaction_read_only'),current_setting('statement_timeout'),current_setting('lock_timeout')")).one())==('on','2s','2s')
            subjects=c.execute(text("SELECT e.employee_id FROM public.employees e WHERE e.supervisor_id=60 AND e.employee_id<>60 AND e.employment_status IN ('Active','Leave') AND EXISTS (SELECT 1 FROM public.employees a WHERE a.employee_id=60 AND a.employment_status='Active') ORDER BY e.employee_id LIMIT 6")).scalars().all()
        node=TeamAnalyticsNode(db)
        comparisons=0; qcount=0; empties=0; pairs=0
        for subject in subjects:
            ctx=TeamContext(Actor(60,'manager'),subject,frozenset({'performance_reviews','q12_results'}))
            for competency,col in COMPETENCIES.items():
                r=node.execute(ctx,ReviewArgs(competency))
                assert r.status=='success',r.gap
                # Independent raw scoped rows, no use of repository aggregate SQL.
                with db.read() as c:
                    rows=c.execute(text(f"""SELECT p.employee_id,r.review_id,r.{col} AS rating,r.review_period
FROM public.employees e JOIN public.employees p ON
(p.employee_id=e.employee_id OR (p.team_id=e.team_id AND p.supervisor_id=60 AND p.employee_id<>60 AND p.employment_status IN ('Active','Leave')))
LEFT JOIN public.performance_reviews r ON r.employee_id=p.employee_id
WHERE e.employee_id=:s AND e.supervisor_id=60 AND e.employee_id<>60 AND e.employment_status IN ('Active','Leave')
AND EXISTS (SELECT 1 FROM public.employees a WHERE a.employee_id=60 AND a.employment_status='Active')"""),{'s':subject}).mappings().all()
                members={x['employee_id']:[] for x in rows}
                for x in rows:
                    if x['review_id'] is not None: members[x['employee_id']].append(x)
                vals={k:[x['rating'] for x in v if x['rating'] is not None] for k,v in members.items()}
                peers=[mean(v) for k,v in vals.items() if k!=subject and v]
                metric=r.review
                assert metric.subject_total==len(members[subject]) and metric.subject_valid==len(vals[subject])
                assert metric.subject_mean==(rounded(mean(vals[subject])) if vals[subject] else None)
                assert metric.eligible_peers==len(members)-1 and metric.contributing_peers==len(peers)
                if peers:
                    assert (metric.peer_mean,metric.peer_median,metric.peer_population_stddev)==tuple(rounded(f(peers)) for f in (mean,median,pstdev))
                    comparisons+=1
                for ref in (*r.subject_samples,*r.peer_samples):
                    assert any(x['review_id']==ref.key and x['employee_id']==ref.employee_id and x['rating']==ref.rating for x in rows)
                if not metric.subject_total: empties+=1
                periods=[x['review_period'] for x in rows if x['review_id'] is not None]
                if periods:
                    exact=node.execute(ctx,ReviewArgs(competency,periods[0]))
                    assert exact.status=='success' and exact.review.subject_total==sum(x['review_period']==periods[0] for x in members[subject])
            discovered=node.execute(ctx,Q12Args())
            assert discovered.status=='success',discovered.gap
            qcount+=len(discovered.q12)
            for rec in discovered.q12:
                ref=rec.reference
                # Independent raw row read with full access predicates repeated.
                with db.read() as c:
                    raw=c.execute(text("""SELECT r.*,s.start_date,s.end_date FROM public.q12_results r
JOIN public.q12_groups g USING(group_id) JOIN public.q12_surveys s USING(survey_id)
JOIN public.employees e ON e.employee_id=:subject
WHERE e.supervisor_id=60 AND e.employee_id<>60 AND e.employment_status IN ('Active','Leave')
AND EXISTS(SELECT 1 FROM public.employees a WHERE a.employee_id=60 AND a.employment_status='Active')
AND (g.group_type='Company' OR g.group_type='Department' AND g.department_id=e.department_id
OR g.group_type='Team' AND g.team_id=e.team_id OR g.group_type='Manager' AND g.manager_id=60)
AND r.survey_id=:s AND r.group_id=:g AND r.question_id=:q"""),dict(subject=subject,s=ref.survey_id,g=ref.group_id,q=ref.question_id)).mappings().one()
                for k in ('mean_score','top_box_pct','benchmark_pct','response_count','is_suppressed','start_date','end_date'):
                    assert getattr(rec,k)==raw[k]
                assert rec.score_counts==tuple(raw[f'score_{i}_count'] for i in range(1,6))
            for a in discovered.q12:
                for b in discovered.q12:
                    if a.reference.group_id==b.reference.group_id and a.reference.question_id==b.reference.question_id and a.end_date<b.start_date:
                        change=node.execute(ctx,Q12Args('compare',(b.reference.survey_id,a.reference.survey_id),a.reference.group_id,a.reference.question_id))
                        assert change.status=='success' and change.change.selectors_reversed
                        assert change.change.mean_delta_rating_points==(rounded(b.mean_score-a.mean_score) if a.mean_score is not None and b.mean_score is not None else None)
                        pairs+=1
                        break
                if pairs: break
        for subject in (60,2147483647):
            ctx=TeamContext(Actor(60,'manager'),subject,frozenset({'performance_reviews','q12_results'}))
            assert node.execute(ctx,ReviewArgs()).status=='denied'
            assert node.execute(ctx,Q12Args()).status=='denied'
        print('catalog_settings_verified:',True,'subjects:',len(subjects),'review_comparisons:',comparisons,'authorized_review_empties:',empties,'q12_records:',qcount,'survey_pairs:',pairs,'denied_verified:',True)
        return 0 if comparisons and qcount and pairs else 2
    except (DatabaseUnavailable,ConfigurationError):
        print('live_smoke: configuration_or_database_unavailable'); return 1
    except Exception:
        print('live_smoke: verification_failed'); return 1
    finally:
        if db: db.close()

if __name__=='__main__': raise SystemExit(main())
