"""Stateless Azure JSON controller; no native tools, history, retries or fallback."""
import json
from contextlib import nullcontext
from dataclasses import dataclass
from .prompt_stats import compact_json, encoded_size
from .controller_instructions import SYSTEM, instructions
from openai import OpenAI, OpenAIError
from .activity_log import ActivityLog
from .task_generation import GenerationUnavailable, provider_reason
from .text_sql_config import TextSqlSettings
from .alpha_models import ControllerOutput, unique_object

MAX_INPUT_BYTES = 128 * 1024
MAX_OUTPUT_BYTES = 16384
MAX_OUTPUT_TOKENS = 2400

CONTROLLER_FAILURES = {
    'model_timeout', 'model_connection', 'model_rate_limited', 'model_authentication',
    'model_provider_failure', 'model_incomplete', 'model_response_shape',
    'model_output_limit', 'model_response_invalid', 'model_input_limit',
    'model_endpoint_not_found',
}


class ControllerUnavailable(GenerationUnavailable):
    """Allowlisted metadata only; never carries provider messages or response text."""
    def __init__(self, reason: str):
        self.reason = reason if reason in CONTROLLER_FAILURES else 'model_provider_failure'
        super().__init__('Controller unavailable', reason=self.reason)




def controller_output_text(response):
    """Accept one final action, ignoring only explicitly phased commentary.

    Never concatenate messages or accept ambiguous/unphased multi-message output.
    Commentary is discarded without parsing, execution, logging or presentation.
    """
    final = None
    commentary = False
    total_bytes = 0
    for item in response.output:
        if item.type == 'reasoning':
            continue
        if (item.type != 'message' or len(item.content) != 1
                or item.content[0].type != 'output_text'):
            raise GenerationUnavailable(reason='model_response_shape')
        raw = item.content[0].text.encode('utf-8')
        total_bytes += len(raw)
        if total_bytes > MAX_OUTPUT_BYTES:
            raise GenerationUnavailable(reason='model_output_limit')
        phase = getattr(item,'phase',None)
        if phase == 'commentary' and final is None:
            commentary = True
            continue
        if phase not in (None,'final_answer') or final is not None or commentary and phase != 'final_answer':
            raise GenerationUnavailable(reason='model_response_shape')
        final = raw
    if final is None:
        raise GenerationUnavailable(reason='model_response_shape')
    return final


@dataclass(frozen=True)
class PreparedRequest:
    messages: list[dict]
    schema: dict
    schema_bytes: int
    total_bytes: int


def prepare_request(payload):
    messages = [{'role': 'system', 'content': instructions(payload)},
                {'role': 'user', 'content': compact_json(payload)}]
    schema = schema_for_payload(payload)
    size = encoded_size(schema)
    return PreparedRequest(messages, schema, size,
                           size + sum(len(m['content'].encode('utf-8')) for m in messages))


class AzureController:
    def __init__(self, settings: TextSqlSettings, activity: ActivityLog | None = None, *, client=None):
        self.settings = settings
        self.activity = activity
        self.client = client

    def turn(self, payload: dict, *, timeout: float) -> bytes:
        return self.turn_prepared(payload, prepare_request(payload), timeout=timeout)

    def turn_prepared(self, payload, request, *, timeout):
        if request.total_bytes > MAX_INPUT_BYTES or timeout <= 0:
            raise ControllerUnavailable('model_input_limit')
        try:
            limit = min(20, timeout)
            transport = (nullcontext(self.client.with_options(timeout=limit)) if self.client else
                         OpenAI(api_key=self.settings.api_key.get_secret_value(),
                                base_url=self.settings.base_url, max_retries=0, timeout=limit))
            with transport as client:
                if self.activity is not None:
                    self.activity.provider_start(self.settings, 'controller_turn', request.messages,
                                                 controller_payload=payload, schema_bytes=request.schema_bytes)
                response = client.responses.create(model=self.settings.model, store=False,
                    max_output_tokens=MAX_OUTPUT_TOKENS, text={'format': {
                        'type': 'json_schema', 'name': 'beta_v2_action', 'strict': True,
                        'schema': request.schema}},
                    input=request.messages)
            if self.activity is not None:
                self.activity.provider_returned('controller_turn', response)
            if response.status != 'completed':
                raise ControllerUnavailable('model_incomplete')
            try:
                raw = controller_output_text(response)
            except GenerationUnavailable as error:
                raise ControllerUnavailable(error.reason) from None
            if not raw or len(raw) > MAX_OUTPUT_BYTES:
                raise ControllerUnavailable('model_output_limit')
            parsed = ControllerOutput.model_validate(json.loads(raw, object_pairs_hook=unique_object))
            return parsed.action.model_dump_json().encode('utf-8')
        except OpenAIError as error:
            reason = provider_reason(error)
            if self.activity is not None:
                self.activity.provider_failure(error, self.settings, 'controller_turn', reason)
            raise ControllerUnavailable(reason) from None
        except (ValueError, TypeError, AttributeError, UnicodeError):
            raise ControllerUnavailable('model_response_invalid') from None


def schema_for_payload(payload):
    view = getattr(payload, 'view', None)
    schema = output_schema(view=view, q12_context_enabled=payload.get('q12_context_enabled', False),
                           final_only=payload.get('final_only', False))
    if view and view.final_allowed and payload.get('results'):
        section = schema['$defs']['Section']['properties']
        results = payload['results']
        result_ids = [r['result_id'] for r in results if 'result_id' in r]
        if result_ids:
            section['result_ids']['items']['enum'] = result_ids
            citations = list(dict.fromkeys(row['citation_id'] for r in results for row in r.get('evidence', [])))
            if citations:
                section['citations']['items']['enum'] = citations
    return schema


def output_schema(*, view=None, q12_context_enabled=False, retrieval_pending=False,
                  q12_references=(), final_only=False):
    schema = ControllerOutput.model_json_schema()
    definitions = schema['$defs']
    plan = definitions['StructuredPlan']['properties']
    if view is not None:
        q12_context_enabled = view.interpretation_enabled
        retrieval_pending = view.pending
        final_only = not view.plan_allowed
        q12_references = tuple(dict(survey_id=s, group_id=g, question_id=q)
                               for s, g, q in sorted(view.references))
        if view.final_allowed:
            # Every integrated projection has a request-local result ID. A writing
            # suggestion cannot occupy a factual section without grounding.
            section = definitions['Section']['properties']
            section['result_ids']['minItems'] = 1
            if view.result_kinds and view.result_kinds <= {'records', 'passages'}:
                section['citations']['minItems'] = 1
            definitions['Final']['properties']['sections']['description'] = (
                'Factual findings grounded in the referenced results. Put all suggested questions in discussion_questions.')
        if not view.result_kinds:
            final = definitions['Final']['properties']
            final['outcome']['enum'] = ['unsupported']
            final['sections']['maxItems'] = 0
            final['data_gaps']['minItems'] = 1
        plan['calls']['maxItems'] = min(plan['calls']['maxItems'], view.dispatches_left)
        branches = plan['calls']['items']['anyOf']
        branches[:] = [branch for branch in branches
                       if definitions[branch['$ref'].split('/')[-1]]['properties']['tool']['const'] in view.tools]
        definitions['EmployeeArguments']['properties']['operation']['enum'] = list(view.employee_operations)
        definitions['SearchArguments']['properties']['categories']['items']['enum'] = list(view.narrative_categories)
    if final_only:
        schema['properties']['action'] = {'$ref': '#/$defs/Final'}
    elif not q12_context_enabled:
        plan['interpretation'] = {'type': 'null'}
    elif retrieval_pending:
        schema['properties']['action'] = {'$ref': '#/$defs/StructuredPlan'}
        plan['interpretation'] = {'$ref': '#/$defs/InterpretationRequest'}
        plan['calls']['items'] = {'$ref': '#/$defs/Q12Call'}
        if view and (view.pending_items or view.pending_topics):
            selection = definitions['InterpretationRequest']['properties']
            for key, choices in [('items', view.pending_items), ('topics', view.pending_topics)]:
                if choices:
                    selection[key]['items']['enum'] = list(choices)
                    selection[key]['maxItems'] = len(choices)
                    if not (view.pending_items and view.pending_topics):
                        selection[key]['minItems'] = 1
                else:
                    selection[key]['maxItems'] = 0
        args = definitions['Q12Arguments']['properties']
        if not q12_references:
            args['operation'] = {'type': 'string', 'enum': ['discover']}
            args['survey_ids']['maxItems'] = 0
            args['group_id'] = {'type': 'null'}
        else:
            if view:
                args['operation']['enum'] = list(view.q12_operations)
            args['survey_ids']['items']['enum'] = sorted({r['survey_id'] for r in q12_references})
            args['group_id'] = {'anyOf': [
                {'type': 'integer', 'enum': sorted({r['group_id'] for r in q12_references})}, {'type': 'null'}]}
    def strict(node):
        if isinstance(node, dict):
            node.pop('default', None)
            node.pop('title', None)
            if node.get('type') == 'object':
                node['additionalProperties'] = False
                node['required'] = list(node.get('properties', {}))
            for value in node.values(): strict(value)
        elif isinstance(node, list):
            for value in node: strict(value)
    strict(schema)
    # The pending phase cannot use other tools/final output. Do not repeatedly
    # transmit their unreachable definitions; factual evidence is unchanged.
    definitions = schema.get('$defs', {})
    reachable = set()
    def visit(node):
        if isinstance(node, dict):
            ref = node.get('$ref', '')
            if ref.startswith('#/$defs/'):
                name = ref.removeprefix('#/$defs/')
                if name not in reachable:
                    reachable.add(name)
                    visit(definitions[name])
            for key, value in node.items():
                if key != '$defs': visit(value)
        elif isinstance(node, list):
            for value in node: visit(value)
    visit(schema)
    schema['$defs'] = {key:value for key,value in definitions.items() if key in reachable}
    return schema


def input_size(payload):
    return prepare_request(payload).total_bytes
