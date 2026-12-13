"""Request-local orchestration over implemented retrieval and analytics nodes."""
from dataclasses import dataclass, asdict
import json
from time import monotonic
from types import MappingProxyType
from typing import Protocol, TypedDict, NotRequired
from openai import OpenAI
from pydantic import BaseModel, ValidationError

from ..repositories.task_records import authorize_subject, DATABASE_RESERVE_SECONDS
from ..repositories.team_analytics import scope_binding, ScopeDenied
from ..database import DatabaseUnavailable
from ..services.access import Actor, DemoError
from ..source_registry import NARRATIVE_REGISTRY
from ..workspace_models import Record, WorkspaceAnswer
from .alpha_models import (FixedArgs, TaskArgs, SearchArguments, Plan, Final,
    AlphaAnswerResult, ExecutionEvent, unique_object, EmployeeArguments, ReviewArguments,
    Q12Arguments, ToolResult, RecordPayload, PassagePayload, AnswerComponent)
from . import analytics_adapters
from . import q12_interpretation as guidance
from .answer_limitations import has_finding, limitation_text
from .answer_prose import check_prose, finding_prose
from .turn_capabilities import TurnPayload, capabilities
from . import alpha_transport
from .alpha_transport import AzureController, ControllerUnavailable, MAX_OUTPUT_BYTES
from .diagnostics import Diagnostics
from .activity_log import ActivityLog
from .evidence_search import EvidenceSearchNode, SearchArgs, SearchContext, SearchBudgets
from .sql_node import execute_task_evidence
from .text_sql_node import TextSqlNode, TextSqlContext
from .task_generation import AzureTaskGenerator, GenerationUnavailable, ProposalGenerator
from .text_sql_config import TextSqlSettings, TextSqlConfigurationError

CATEGORIES = frozenset({'project_tasks', 'employee_goals', 'employee_training', 'q12_results', *NARRATIVE_REGISTRY})
MAX_DISPATCHES = 6
MAX_TURNS = 7
MAX_CALLS = 9
DEADLINE_SECONDS = 90
SYNTHESIS_RESERVE = 12
# Three calls * eight rows/passages. Text maximum = 3*4000; task labels <=180 each.
MAX_EVIDENCE = 48
MAX_EVIDENCE_CHARS = 24000
MAX_BUNDLE_BYTES = 256 * 1024


def authorize(database, actor, subject_id, categories, deadline):
    # Keep this boundary independently injectable in orchestration tests.
    return authorize_subject(database, actor, subject_id, deadline)


def emit(diagnostics, *args, **kwargs):
    try:
        diagnostics.emit(*args, **kwargs)
    except Exception:
        pass


@dataclass(frozen=True)
class ToolSpec:
    arguments: type[BaseModel]
    description: str


class Controller(Protocol):
    def turn(self, payload: dict, *, timeout: float) -> bytes: ...


class ToolEnvelope(TypedDict):
    tool: str
    outcome: str
    coverage: str
    gaps: list[str]
    evidence: list[dict]
    selection: NotRequired[dict]
    categories: NotRequired[list[dict]]


REGISTRY = MappingProxyType({
    'task_evidence': ToolSpec(FixedArgs, 'Unfiltered snapshot: up to eight latest-created tasks with recorded statuses/dates; no metrics.'),
    'text_sql': ToolSpec(TaskArgs, 'Translate a task-only subquestion and retrieve up to eight tasks. Optional single status, explicit completion-date bounds, latest_created/latest_completed ordering only. No SQL, metrics or relative windows. Already performs retrieval.'),
    'evidence_search': ToolSpec(SearchArguments, 'Lexical OR token search of permitted narrative categories, bounded candidates/prefixes and at most eight passages. Query contains search terms; categories are explicit. No semantic/exhaustive search.'),
    'employee_analytics': ToolSpec(EmployeeArguments, 'Full-population all-time task, goal STATUS or training completion. Returns server-calculated counts, denominator, percentage, definition and illustrative sources. Never continuous goal progress.'),
    'review_comparison': ToolSpec(ReviewArguments, 'Compare recorded competency ratings with authorized current teammates. Default window=all_time and review_period=null. Only window=exact_label accepts an actual source review_period label supplied by the user. Never use all-time as a period label. Equal-employee peer statistics; no ranking.'),
    'q12_results': ToolSpec(Q12Arguments, 'Discover accessible Q01-Q12 survey/group/item combinations; retrieve recorded results; compare two surveys for the same group/item. Prefer an item filter when the question or interpretation identifies a dimension (recognition Q04, role clarity Q01, development Q06/Q11/Q12). Choose relevant items; broad discovery is useful for ambiguous or multi-dimensional requests. Avoid redundant broad calls. If discovery is truncated, narrow to a returned group and item to discover more waves. Compare using actual returned IDs and real intervals. Group context only; no official interpretation.'),
})


@dataclass(frozen=True)
class Scope:
    actor: Actor
    subject_id: int
    categories: frozenset[str] = CATEGORIES


@dataclass
class Budget:
    deadline: float
    calls: int = 0

    def consume(self, *, reserve: float, keep_final: bool = False) -> float:
        if self.calls >= MAX_CALLS - int(keep_final):
            raise GenerationUnavailable('budget_exhausted')
        timeout = min(20, self.deadline - monotonic() - reserve)
        if timeout <= 0:
            raise GenerationUnavailable('budget_exhausted')
        self.calls += 1
        return timeout


class BudgetedGenerator:
    def __init__(self, generator, budget, check_scope):
        self.generator, self.budget, self.check_scope = generator, budget, check_scope

    def generate(self, question, *, repair, timeout):
        self.check_scope()
        allowed = self.budget.consume(reserve=SYNTHESIS_RESERVE + DATABASE_RESERVE_SECONDS, keep_final=True)
        return self.generator.generate(question, repair=repair, timeout=min(timeout, allowed))


FAILURE_MESSAGES = {
    'model_endpoint_not_found': 'Azure returned HTTP 404 for the model request. Check the configured Azure endpoint, API route and deployment name.',
    'data_unavailable': 'The assistant could not verify access to the selected employee’s records. Check the database connection and retry.',
    'model_timeout': 'The Azure model request timed out. Please retry.',
    'model_connection': 'The assistant could not connect to the Azure model. Check the connection and retry.',
    'model_rate_limited': 'Azure is limiting model requests. Wait a moment before retrying.',
    'model_authentication': 'Azure rejected the application credentials or model permissions. Check the private Azure configuration.',
    'model_provider_failure': 'Azure could not complete the model request. Check the deployment configuration and retry.',
    'model_incomplete': 'The model stopped before completing its response. Please retry.',
    'model_response_shape': 'The model returned an unexpected response format. The assistant rejected it. Please retry.',
    'model_output_limit': 'The model response exceeded the assistant’s output limits or was empty. Please retry with a narrower question.',
    'model_response_invalid': 'The model response did not match the assistant’s required format. Please retry.',
    'model_input_limit': 'This question and its evidence exceed the assistant’s input limit. Try a narrower question.',
    'budget_exhausted': 'The assistant reached its execution limit before completing the answer. Try a narrower question.',
    'invalid_citations_or_outcome': 'The answer failed source-reference validation. The assistant rejected it. Please retry.',
    'technical_answer_text': 'The assistant could not format a readable answer. Please retry.',
    'invalid_plan': 'The model requested an invalid or repeated tool operation. The assistant rejected it. Please retry.',
    'unavailable': 'The assistant could not complete a valid answer. Please retry.',
}


def unavailable(reason='unavailable'):
    reason = reason if reason in FAILURE_MESSAGES else 'unavailable'
    error = DemoError(503, 'alpha_unavailable', f'{FAILURE_MESSAGES[reason]} ({reason})')
    error.alpha_reason = reason
    return error


def observed_references(artifacts):
    return frozenset((row.reference.survey_id, row.reference.group_id, row.reference.question_id)
                     for result in artifacts if result.tool == 'q12_results' and result.outcome == 'success'
                     for row in result.payload.result.q12)


def validate_references(args, observed, *, pending):
    if not observed:
        if pending and (args.operation != 'discover' or args.survey_ids or args.group_id is not None):
            raise ValueError('invalid_guidance_retrieval')
        return
    if args.operation == 'discover':
        # Narrowing can seek a new wave or item within a previously seen group.
        if not pending:
            return
        matching = [(s, g) for s, g, _ in observed if args.group_id in (None, g)]
    else:
        if not pending and not args.survey_ids:
            return
        matching = [(s, g) for s, g, q in observed
                    if args.group_id in (None, g) and args.question_id in (None, q)]
    if not matching or not set(args.survey_ids) <= {s for s, _ in matching}:
        raise ValueError('invalid_guidance_selectors')


class BetaAssistant:
    def __init__(self, database, settings, controller: Controller | None = None,
                 generator: ProposalGenerator | None = None):
        self.database, self.settings = database, settings
        self.controller, self.generator = controller, generator
        self._provider = None

    def warm(self):
        """Prepare the optional presentation transport without sending a request."""
        if self._provider is None:
            private = TextSqlSettings.from_environment()
            client = OpenAI(api_key=private.api_key.get_secret_value(),
                            base_url=private.base_url, max_retries=0)
            self._provider = private, client

    def close(self):
        if self._provider is not None:
            _, client = self._provider
            client.close()
            self._provider = None

    def answer(self, actor, subject_id, question, *, q12_context: bool = True):
        started = monotonic()
        diagnostics = Diagnostics(self.settings.demo_diagnostics)
        activity = ActivityLog(self.settings.save_agent_logs, diagnostics.request_id, self.settings)
        budget = Budget(started + DEADLINE_SECONDS)
        emit(diagnostics, 'alpha', 'started', started)
        try:
            result = self._answer(Scope(actor, subject_id), question, budget, diagnostics, activity,
                q12_context=q12_context)
            activity.finish(result, budget.calls)
            outcome = result.outcome
            return result
        except DemoError as error:
            outcome = 'denied' if error.status in (403, 404) else 'unavailable'
            activity.fail(getattr(error, 'alpha_reason',
                          'scope_denied' if outcome == 'denied' else 'configuration_or_request_failure'),
                          budget.calls, outcome == 'denied')
            if hasattr(error, 'alpha_reason'):
                try:
                    emit(diagnostics, 'alpha_failure', error.alpha_reason, started)
                except Exception:
                    pass
            raise
        except Exception:
            activity.fail('unexpected_failure', budget.calls)
            raise
        finally:
            try:
                emit(diagnostics, 'alpha', locals().get('outcome', 'unavailable'), started)
            except Exception:
                pass

    def _check_scope(self, scope, budget):
        if type(scope.categories) is not frozenset or not scope.categories or not scope.categories <= CATEGORIES:
            raise DemoError(403, 'alpha_access_denied', 'Assistant category access denied.')
        status = authorize(self.database, scope.actor, scope.subject_id, scope.categories, budget.deadline)
        if status == 'denied':
            raise DemoError(404, 'employee_unavailable', 'Employee unavailable in the current report scope.')
        if status != 'success':
            raise unavailable('data_unavailable')

    def _answer(self, scope, question, budget, diagnostics, activity=None, *, q12_context: bool = True):
        if activity is None:
            activity = ActivityLog(False, diagnostics.request_id)
        if type(question) is not str or not question.strip() or len(question) > 1000 or '\x00' in question:
            raise DemoError(422, 'invalid_alpha_question', 'Enter a question of 1–1,000 characters.')
        if type(q12_context) is not bool:
            raise DemoError(422, 'invalid_q12_context', 'Q12 context must be enabled or disabled.')
        bindings = []
        def check_scope():
            began = monotonic()
            try:
                self._check_scope(scope, budget)
                for group_ids, binding in bindings:
                    if scope_binding(self.database,scope.actor,scope.subject_id,group_ids,budget.deadline,monotonic) != binding:
                        raise ScopeDenied
            except ScopeDenied:
                raise DemoError(404, 'employee_unavailable', 'Employee unavailable in the current report scope.') from None
            except TimeoutError:
                raise unavailable('budget_exhausted') from None
            except DatabaseUnavailable:
                raise unavailable('data_unavailable') from None
            except DemoError as error:
                emit(diagnostics, 'alpha_scope', 'failure', began, reason=(
                    'scope_denied' if error.status in (403, 404) else 'data_unavailable'))
                raise
            emit(diagnostics, 'alpha_scope', 'success', began)

        check_scope()
        activity.start(scope, question, q12_context=q12_context)
        try:
            if self.controller is None or self.generator is None:
                if self._provider is None:
                    private, client = TextSqlSettings.from_environment(), None
                else:
                    private, client = self._provider
                controller = self.controller or AzureController(private, activity, client=client)
                generator = self.generator or AzureTaskGenerator(private, activity, client=client)
            else:
                controller, generator = self.controller, self.generator
        except TextSqlConfigurationError:
            emit(diagnostics, 'alpha_configuration', 'failure', monotonic(), reason='model_not_configured')
            error = DemoError(503, 'alpha_unavailable', 'The Azure application model is not configured. Configure GW_AZURE_* privately and retry.')
            error.alpha_reason = 'model_not_configured'
            raise error from None
        generator = BudgetedGenerator(generator, budget, check_scope)
        results, artifacts, events, evidence, seen = [], [], [], {}, set()
        guidance_request = None
        guidance_input = None
        guidance_output = None
        protocol_error = None
        correction_used = False
        correction_final_only = False
        try:
            for turn in range(MAX_TURNS):
                check_scope()  # before every external processing boundary
                final_only = correction_final_only or turn == MAX_TURNS - 1 or len(events) == MAX_DISPATCHES or budget.calls >= MAX_CALLS - 1
                timeout = budget.consume(reserve=DATABASE_RESERVE_SECONDS)
                began = monotonic()
                emit(diagnostics, 'alpha_controller', 'started', began, count=turn + 1)
                activity.controller_start(turn + 1)
                try:
                    guidance_pending = False
                    if q12_context and guidance_request is not None and (guidance_request.items or guidance_request.topics):
                        try:
                            guidance_input = guidance.authorized_input(guidance_request, artifacts, evidence,
                                scope.categories, diagnostics.request_id)
                            if (guidance_input is None and 'q12_results' in scope.categories
                                    and guidance.awaiting_retrieval(guidance_request, artifacts)):
                                guidance_pending = not final_only
                                guidance_output = None if guidance_pending else guidance.retrieval_required()
                            else:
                                guidance_output = (guidance.select(guidance_input, deadline=budget.deadline-SYNTHESIS_RESERVE-DATABASE_RESERVE_SECONDS)
                                    if guidance_input is not None else guidance.unavailable())
                        except (ValueError, TypeError, ValidationError):
                            guidance_output = guidance.unavailable()
                    # Ordinary factual queries may use independent user-supplied selectors.
                    # A pending handoff can also reuse references from earlier successful retrieval.
                    references = observed_references(
                        a for a in artifacts if guidance_pending or a.operation == 'discover')
                    view = capabilities(scope.categories, artifacts, references,
                        turns_left=MAX_TURNS-turn, dispatches_left=MAX_DISPATCHES-len(events),
                        calls_left=MAX_CALLS-budget.calls, final_only=final_only, pending=guidance_pending,
                        enabled=q12_context, correction=protocol_error, selection=guidance_request)
                    payload = TurnPayload(view, question=question.strip(), results=list(results),
                        final_only=not view.plan_allowed, q12_context_enabled=q12_context)
                    if view.plan_allowed:
                        payload['registry'] = {name: REGISTRY[name].description for name in view.tools}
                        payload['remaining'] = dict(turns=view.turns_left, dispatches=view.dispatches_left,
                                                    shared_calls_after_turn=view.calls_left)
                    if protocol_error:
                        payload['protocol_error'] = protocol_error
                    prepared = None
                    if guidance_pending:
                        payload['interpretation_pending'] = dict(selection=guidance_request.model_dump(mode='json'))
                    elif guidance_output is not None:
                        payload['interpretation'] = guidance_output.model_dump(mode='json')
                        prepared = alpha_transport.prepare_request(payload)
                        if prepared.total_bytes > alpha_transport.MAX_INPUT_BYTES:
                            prepared = None
                            guidance_output = guidance.unavailable()
                            payload['interpretation'] = guidance_output.model_dump(mode='json')
                    if guidance_pending or guidance_output is not None:
                        emit(diagnostics, 'q12_guidance', 'pending' if guidance_pending else guidance_output.status,
                            monotonic(), reason='q12_retrieval_required' if guidance_pending else None,
                            count=0 if guidance_pending else len(guidance_output.items))
                    timeout = min(timeout, budget.deadline-monotonic()-DATABASE_RESERVE_SECONDS)
                    if timeout <= 0:
                        raise GenerationUnavailable('budget_exhausted')
                    if isinstance(controller, AzureController):
                        prepared = prepared or alpha_transport.prepare_request(payload)
                        raw = controller.turn_prepared(payload, prepared, timeout=timeout)
                    else:
                        raw = controller.turn(payload, timeout=timeout)
                except GenerationUnavailable as error:
                    reason = getattr(error, 'reason', None)
                    activity.controller_end(reason=reason if reason in FAILURE_MESSAGES else 'model_provider_failure')
                    emit(diagnostics, 'alpha_controller', 'failure', began,
                                     reason=getattr(error, 'reason', 'model_provider_failure'))
                    if (getattr(error, 'reason', None) == 'model_response_shape'
                            and not correction_used and turn < MAX_TURNS - 1 and budget.calls < MAX_CALLS):
                        correction_used = True
                        activity.correction('model_response_shape')
                        protocol_error = 'Return exactly one JSON action in one final message, without commentary or simulated results.'
                        continue
                    raise
                emit(diagnostics, 'alpha_controller', 'success', began, count=turn + 1)
                if monotonic() >= budget.deadline or not isinstance(raw, bytes) or len(raw) > MAX_OUTPUT_BYTES:
                    raise ValueError('late_or_large_response')
                # Reject duplicate JSON keys rather than accepting the final override.
                decoded = json.loads(raw, object_pairs_hook=unique_object)
                if decoded.get('kind') == 'final':
                    if not view.final_allowed:
                        # The production schema forbids this final. Preserve that
                        # boundary for injected controllers without a new retry.
                        raise ValueError('q12_retrieval_pending')
                    final = Final.model_validate(decoded)
                    activity.controller_end(action='final')
                    check_scope()  # discard everything after scope loss
                    try:
                        if guidance_output is not None:
                            guidance_output = guidance.validate_delivery(guidance_output, guidance_input,
                                deadline=budget.deadline)
                        answer = self._finish(final, evidence, results, events, budget.calls, turn + 1, artifacts, guidance_output)
                        if monotonic() >= budget.deadline:
                            raise TimeoutError
                    except ValueError as error:
                        reason = 'technical_answer_text' if str(error) == 'technical_answer_text' else 'invalid_citations_or_outcome'
                        emit(diagnostics, 'alpha_final_validation', 'failure', began, reason=reason)
                        if not correction_used and turn < MAX_TURNS - 1 and budget.calls < MAX_CALLS:
                            correction_used = True
                            activity.correction(reason)
                            correction_final_only = True
                            protocol_error = ('Return a corrected final action. Reference actual result_id values using result_ids, and only applicable citation_id values. '
                                              'Metrics can reference a successful result without row citations. Empty/failed lookups are represented by server-owned limitation components. '
                                              'Keep cited findings for useful results; describe unanswered conditions in data_gaps. Never invent citations for an empty/failed lookup. '
                                              'Unsupported requires sections:[] and a nonempty data_gaps list.')
                            if reason == 'technical_answer_text':
                                protocol_error = ('Rewrite paragraphs, questions and gaps in plain language. Put row IDs only in citations '
                                                  'and result IDs only in result_ids. Keep the findings and their structured links.')
                            continue
                        raise
                    emit(diagnostics, 'alpha_final_validation', 'success', began, count=len(evidence))
                    return answer
                plan = Plan.model_validate(decoded)
                if guidance_pending and (plan.interpretation is None or not (
                        plan.interpretation.items or plan.interpretation.topics)):
                    raise ValueError('missing_interpretation_selection')
                if guidance_pending and (not set(plan.interpretation.items) <= set(view.pending_items)
                        or not set(plan.interpretation.topics) <= set(view.pending_topics)):
                    raise ValueError('unrequested_interpretation_selection')
                if not view.plan_allowed or len(events) + len(plan.calls) > MAX_DISPATCHES:
                    raise ValueError('tool_budget')
                task_tools = {e.tool for e in events} | {c.tool for c in plan.calls}
                if {'task_evidence', 'text_sql'}.issubset(task_tools):
                    raise ValueError('overlapping_task_strategies')
                # Validate the whole batch before any dispatch, including duplicates and extra keys.
                validated, batch = [], set()
                unrequested_period = False
                for call in plan.calls:
                    if call.tool not in view.tools:
                        raise ValueError('unavailable_tool')
                    args = REGISTRY[call.tool].arguments.model_validate(call.arguments)
                    if isinstance(args, Q12Arguments):
                        validate_references(args, view.references, pending=view.pending)
                    if not analytics_adapters.required_categories(call.tool,args) <= scope.categories:
                        raise ValueError('category_denied')
                    if isinstance(args,Q12Arguments) and (len(set(args.survey_ids))!=len(args.survey_ids)
                            or args.operation=='compare' and (len(args.survey_ids)!=2 or args.group_id is None or args.question_id is None)):
                        raise ValueError('invalid_selectors')
                    if isinstance(args,ReviewArguments) and args.review_period and '\x00' in args.review_period:
                        raise ValueError('invalid_period')
                    if isinstance(args,ReviewArguments) and args.review_period is not None and args.review_period not in question:
                        unrequested_period = True
                    if isinstance(args,ReviewArguments) and args.review_period is not None:
                        alias = args.review_period.lower().replace('_','').replace('-','').replace(' ','')
                        if alias == 'alltime' and not any(q+args.review_period+q in question for q in ('"', "'")):
                            unrequested_period = True
                    if isinstance(args, SearchArguments) and len(set(args.categories)) != len(args.categories):
                        raise ValueError('duplicate_categories')
                    if isinstance(args, SearchArguments):
                        args = args.model_copy(update={'categories': sorted(args.categories)})
                    signature_args = args.model_dump()
                    if isinstance(args,Q12Arguments):
                        signature_args['survey_ids'] = sorted(args.survey_ids)
                    signature = call.tool + json.dumps(signature_args, sort_keys=True)
                    if signature in seen or signature in batch:
                        raise ValueError('repeated_call')
                    batch.add(signature)
                    validated.append((call.tool, args))
                if unrequested_period:
                    activity.controller_end(action='tools', reason='unrequested_period_filter')
                    if correction_used or turn == MAX_TURNS - 1:
                        raise ValueError('unrequested_period_filter')
                    correction_used = True
                    activity.correction('unrequested_period_filter')
                    protocol_error = ('No exact source review-period label was supplied in the question. '
                                      'For an unfiltered/all-time request, use window=all_time and review_period=null. '
                                      'If the question instead requires a relative/unresolved period, state that limitation; '
                                      'do not silently drop a requested time condition. '
                                      'No calls from the rejected batch were executed.')
                    continue
                if sum(name == 'text_sql' for name, _ in validated) >= view.calls_left:
                    raise ValueError('tool_budget')
                protocol_error = None
                seen.update(batch)
                guidance_request = plan.interpretation if view.interpretation_enabled else None
                guidance_output = None
                activity.controller_end(action='tools', tools=[name for name, _ in validated])
                for name, args in validated:
                    check_scope()
                    began = monotonic()
                    emit(diagnostics, 'alpha_dispatch_' + name, 'started', began)
                    result_id = f'result:{diagnostics.request_id}:{len(events)+1}'
                    if name in ('employee_analytics','review_comparison','q12_results'):
                        team = name != 'employee_analytics'
                        groups = (args.group_id,) if isinstance(args,Q12Arguments) and args.group_id is not None else ()
                        binding = scope_binding(self.database,scope.actor,scope.subject_id,groups,budget.deadline,monotonic) if team else None
                        activity.tool_start(name, args, result_id)
                        artifact, sources = analytics_adapters.dispatch(self.database,name,args,scope,
                            budget.deadline-SYNTHESIS_RESERVE,diagnostics,result_id)
                        if team:
                            returned_groups = tuple(sorted(set(groups) | {q.reference.group_id for q in artifact.payload.result.q12}))
                            after = scope_binding(self.database,scope.actor,scope.subject_id,returned_groups,budget.deadline,monotonic)
                            if after[:4] != binding[:4] or groups and after != binding:
                                raise ScopeDenied
                            bindings.append((returned_groups,after))
                        result = analytics_adapters.projection(artifact,sources)
                    else:
                        activity.tool_start(name, args, result_id)
                        result, sources = self._dispatch(name,args,scope,budget,diagnostics,generator)
                        payload = (PassagePayload(records=sources,categories=result.get('categories',[]))
                                   if name=='evidence_search' else RecordPayload(records=sources))
                        artifact = ToolResult(result_id=result_id,tool=name,operation=name,
                            selection=result.get('selection',args.model_dump(mode='json')),outcome=result['outcome'],
                            coverage=result['coverage'],gaps=result['gaps'],source_ids=[s.record_id for s in sources],payload=payload)
                        result = analytics_adapters.projection(artifact,sources)
                    emit(diagnostics, 'alpha_dispatch_' + name, result['outcome'], began, count=len(sources))
                    activity.tool_end(artifact)
                    if result['outcome'] == 'denied':
                        raise DemoError(404, 'employee_unavailable', 'Employee unavailable in the current report scope.')
                    if monotonic() >= budget.deadline:
                        raise ValueError('late_result')
                    for source in sources:
                        evidence.setdefault(source.record_id,source)
                    artifacts.append(artifact)
                    if len(evidence) > MAX_EVIDENCE or self._text_size(results+[result]) > MAX_EVIDENCE_CHARS:
                        raise ValueError('evidence_budget')
                    events.append(ExecutionEvent(tool=name, outcome=result['outcome'], evidence_count=len(sources),
                        duration_ms=max(0, round((monotonic()-began)*1000)), coverage=result['coverage'],
                        operation=artifact.operation,result_id=result_id))
                    results.append(result)
            raise ValueError('turn_budget')
        except ScopeDenied:
            raise DemoError(404, 'employee_unavailable', 'Employee unavailable in the current report scope.') from None
        except TimeoutError:
            raise unavailable('budget_exhausted') from None
        except DatabaseUnavailable:
            raise unavailable('data_unavailable') from None
        except ControllerUnavailable as error:
            raise unavailable(error.reason) from None
        except GenerationUnavailable as error:
            raise unavailable('budget_exhausted' if str(error) == 'budget_exhausted' else 'model_provider_failure') from None
        except ValidationError:
            emit(diagnostics, 'alpha_protocol_validation', 'failure', monotonic(), reason='model_response_invalid')
            raise unavailable('model_response_invalid') from None
        except (ValueError, TypeError, KeyError, AttributeError, UnicodeError) as error:
            code = str(error) if type(error) is ValueError else ''
            detail = code if code in {
                'invalid_citations_or_outcome', 'technical_answer_text', 'late_or_large_response', 'late_result',
                'turn_budget', 'tool_budget', 'evidence_budget', 'overlapping_task_strategies',
                'duplicate_categories', 'repeated_call',
            } else 'invalid_model_action'
            emit(diagnostics, 'alpha_protocol_validation', 'failure', monotonic(), reason=detail)
            reason = (code if code in {'invalid_citations_or_outcome', 'technical_answer_text'}
                      else 'budget_exhausted' if code in {'late_or_large_response','late_result','turn_budget','tool_budget','evidence_budget'}
                      else 'invalid_plan')
            raise unavailable(reason) from None

    def _dispatch(self, name: str, args: BaseModel, scope: Scope, budget: Budget,
                  diagnostics: Diagnostics, generator: ProposalGenerator) -> tuple[ToolEnvelope, list[Record]]:
        # Reserve synthesis time. Existing nodes retain their own smaller defaults.
        deadline = budget.deadline - SYNTHESIS_RESERVE
        sources, details, gaps = [], {}, []
        if name == 'task_evidence':
            result = execute_task_evidence(self.database, scope.actor, scope.subject_id,
                'task_evidence', {}, diagnostics, deadline=deadline)
            outcome = result.status
            coverage = 'partial' if result.truncated else 'complete' if result.rows else 'empty'
            rows = result.rows
            gaps = ['Task evidence contains at most eight latest-created rows; no all-time metrics.']
        elif name == 'text_sql':
            result = TextSqlNode(self.database, generator).execute(
                TextSqlContext(scope.actor, scope.subject_id, scope.categories), args.question, diagnostics,
                deadline=deadline)
            outcome, coverage, rows = result.status, result.coverage, result.rows
            if result.proposal:
                details['selection'] = result.proposal.model_dump(mode='json')
            gaps = ['Task evidence contains at most eight rows for the actual selection; no all-time metrics.']
            if result.gap:
                gaps.append(result.gap)
        else:
            seconds = min(30, deadline - monotonic())
            if seconds <= 0:
                emit(diagnostics, 'alpha_node_evidence_search', 'unavailable', monotonic(), reason='budget_exhausted')
                return dict(tool=name, outcome='unavailable', coverage='no_evidence', evidence=[], gaps=['budget_exhausted']), []
            context = SearchContext(scope.actor, scope.subject_id, scope.categories & frozenset(NARRATIVE_REGISTRY),
                                    diagnostics.request_id, SearchBudgets(seconds=seconds))
            result = EvidenceSearchNode(self.database).execute(context, SearchArgs(args.query, tuple(args.categories)), diagnostics)
            outcome, coverage, rows = result.status, result.completeness, ()
            details['categories'] = [asdict(c) for c in result.coverage]
            gaps = ['Narrative search uses lexical OR tokens, lowest 40 keys per category and first 4000 code points per field; up to eight 500-character passages. Complete/empty covers this bounded domain only.']
            if result.gap:
                gaps.append(result.gap)
            for passage in result.passages:
                ref = passage.reference
                sources.append(Record(record_id=ref.passage_id, category=ref.source_type, title=ref.label,
                    fields={'row_id': ref.record_id, 'field': ref.field, 'start': ref.start, 'end': ref.end,
                            'snippet': passage.text, 'field_truncated': passage.field_truncated,
                            **{k: v.isoformat() if hasattr(v, 'isoformat') else v for k, v in ref.metadata}}))
        for row in rows:
            sources.append(Record(record_id=row.record_id, category=row.source_type, title=row.label,
                status=row.status, date=row.date.isoformat() if row.date else None,
                fields={'status': row.status, 'completion_date': row.date.isoformat() if row.date else None}))
        if outcome != 'success':
            sources = []
            coverage = 'no_evidence'
            gaps.append(f'{name}: {outcome}; failed retrieval does not mean no records.')
        emit(diagnostics, 'alpha_node_' + name, outcome, monotonic(),
                         reason=getattr(result, 'gap', None) or (
                             'no_matching_evidence' if outcome == 'success' and not sources else None),
                         count=len(sources))
        return dict(tool=name, outcome=outcome, coverage=coverage, gaps=gaps, **details,
                    evidence=[{'citation_id': s.record_id, **s.model_dump(mode='json')} for s in sources]), sources

    @staticmethod
    def _text_size(value):
        # Conservatively count every string value (including definitions and IDs),
        # not only snippets. JSON byte ceilings are checked separately.
        if isinstance(value,str): return len(value)
        if isinstance(value,dict): return sum(BetaAssistant._text_size(v) for v in value.values())
        if isinstance(value,(tuple,list)): return sum(BetaAssistant._text_size(v) for v in value)
        return 0

    @staticmethod
    def _finish(final, evidence, results, events, calls, turns, artifacts=(), interpretation=None):
        by_id = {r.result_id:r for r in artifacts}
        components = []
        sections = []
        limitations = {r.result_id: limitation_text(r) for r in artifacts}
        if artifacts and all(r.operation == 'discover' for r in artifacts):
            for r in artifacts:
                if r.source_ids and not limitations[r.result_id]:
                    limitations[r.result_id] = 'Discovery identified survey items. Recorded values or changes require retrieval or comparison.'
        shown_limitations = set()

        def add_limitation(result_id):
            text = limitations[result_id]
            if text and result_id not in shown_limitations:
                components.append(AnswerComponent(kind='limitation', text=text,
                    result_ids=[result_id], source_ids=[]))
                shown_limitations.add(result_id)

        for section in final.sections:
            ids = list(dict.fromkeys(section.result_ids))
            # Legacy controller fixtures/clients can still ground record sections
            # with row citations. Analytics must explicitly reference result IDs.
            if not ids and section.citations:
                ids = [r.result_id for r in artifacts if set(section.citations) & set(r.source_ids)]
            if any(i not in by_id for i in ids): raise ValueError('invalid_citations_or_outcome')
            linked = [by_id[i] for i in ids if by_id[i].operation != 'discover']
            if not linked and section.citations:
                raise ValueError('invalid_citations_or_outcome')
            if not linked and ids:
                continue  # Discovery metadata cannot ground model-written findings.
            ids = [r.result_id for r in linked]
            available = {sid for r in linked for sid in r.source_ids}
            # Old/new controllers may narrate an empty/failed lookup as a section.
            # Replace only gap-only, explicitly linked, uncited sections. Never
            # accept their prose as a finding, repair bogus IDs, or waive citations
            # for a populated record/passage result.
            if not section.citations and linked and all(not has_finding(r) for r in linked):
                for r in linked:
                    add_limitation(r.result_id)
                continue
            usable = any(has_finding(r) for r in linked)
            if (not usable or any(c not in available for c in section.citations)
                    or not section.citations and not any(r.payload.kind in ('employee_metric','review_comparison','q12_records','q12_change')
                        and has_finding(r) for r in linked)):
                raise ValueError('invalid_citations_or_outcome')
            kinds = {r.payload.kind for r in linked}
            text = finding_prose(section.text, section.citations, ids)
            components.append(AnswerComponent(kind=next(iter(kinds)) if len(kinds)==1 else 'mixed',
                text=text,result_ids=ids,source_ids=section.citations))
            sections.append(section.model_copy(update={'text':text, 'result_ids':ids}))
        # A missing model summary must not hide an independent empty/failed part.
        for r in artifacts:
            add_limitation(r.result_id)
        citations = list(dict.fromkeys(c for section in sections for c in section.citations))
        useful = any(r.outcome=='success' or r.payload.kind=='q12_records' and r.source_ids for r in artifacts)
        outcome = final.outcome
        # A mixed answer with validated findings remains supported. Conversely,
        # failure-only explanations are not supported factual answers.
        if shown_limitations:
            if sections:
                outcome = 'supported'
            elif not useful or all(r.operation == 'discover' for r in artifacts):
                outcome = 'unsupported'
        if (any(c not in evidence for c in citations)
                or outcome=='unsupported' and (sections or not (final.data_gaps or shown_limitations))
                or outcome=='supported' and not useful
                or outcome=='supported' and not sections and any(r.source_ids and r.operation != 'discover' or
                    r.payload.kind=='employee_metric' and r.payload.result.metric is not None or
                    r.payload.kind=='review_comparison' and r.payload.result.review is not None for r in artifacts)):
            raise ValueError('invalid_citations_or_outcome')
        for text in (*final.discussion_questions, *final.data_gaps):
            check_prose(text)
        gaps = list(dict.fromkeys(final.data_gaps + [c.text for c in components if c.kind=='limitation']
                                 + [g for r in results for g in r['gaps']]))
        if not evidence:
            gaps.append('No sampled source rows returned; consult metric definitions and coverage. This does not establish absence of relevant records.')
        gaps.append('References validate membership and result association, not factual entailment. Each question is independent.')
        if interpretation is not None:
            for text in interpretation.limitations:
                components.append(AnswerComponent(kind='limitation', text=text,
                    result_ids=list(dict.fromkeys(a.result_id for i in interpretation.items for a in i.artifacts)),
                    source_ids=[]))
            gaps = list(dict.fromkeys(gaps + list(interpretation.limitations)))
        answer = '\n\n'.join(c.text for c in components) or 'I could not find supported information to answer this question. See the limitations below.'
        result = AlphaAnswerResult(mode='alpha',outcome=outcome,sections=sections,
            content=WorkspaceAnswer(answer=answer,discussion_questions=final.discussion_questions[:2] if interpretation is not None else final.discussion_questions,
                data_gaps=gaps,cited_record_ids=citations),sources=list(evidence.values()),execution=events,
            model_calls=calls,controller_turns=turns,results=list(artifacts),components=components,
            partial=bool(shown_limitations) or bool(sections) and (bool(final.data_gaps) or any(r.outcome!='success' for r in artifacts)))
        if interpretation is not None:
            result.interpretation = guidance.provenance(interpretation)
            result.partial = result.partial or interpretation.status in ('partial','unavailable')
        if len(result.model_dump_json().encode()) > MAX_BUNDLE_BYTES: raise ValueError('evidence_budget')
        return result


# Existing integrations may import the original class name.
AlphaAssistant = BetaAssistant
