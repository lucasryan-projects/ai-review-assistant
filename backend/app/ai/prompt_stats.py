"""Numeric activity metadata for the integrated Responses transports."""
import json


def compact_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def encoded_size(value):
    return len(compact_json(value).encode('utf-8'))


def prompt_component_bytes(messages, controller_payload=None, schema_bytes=None):
    """Partition local prompt bytes using the JSON encoding used by the controller."""
    sizes = {'system_instructions': len(messages[0]['content'].encode('utf-8'))}
    user_bytes = len(messages[1]['content'].encode('utf-8'))
    if controller_payload is None:
        sizes['user_question'] = user_bytes
        if len(messages) == 3:
            sizes['repair_instructions'] = len(messages[2]['content'].encode('utf-8'))
        return sizes

    payload_sizes = {}
    for field, component in (('question', 'user_question'), ('registry', 'tool_registry'),
                             ('interpretation', 'q12_guidance')):
        if field in controller_payload:
            payload_sizes[component] = encoded_size(controller_payload[field])
    for result in controller_payload.get('results', []):
        component = 'q12_results' if result.get('tool') == 'q12_results' else 'other_tool_results'
        payload_sizes[component] = payload_sizes.get(component, 0) + encoded_size(result)
    # Everything else in the serialized user message, including JSON framing,
    # control flags, correction text and pending retrieval instructions.
    payload_sizes['controller_context'] = user_bytes - sum(payload_sizes.values())
    return {**sizes, 'response_schema': schema_bytes, **payload_sizes}


def response_token_usage(response):
    """Select only counters actually supplied on the SDK usage object."""
    usage = getattr(response, 'usage', None)
    inputs = getattr(usage, 'input_tokens_details', None)
    outputs = getattr(usage, 'output_tokens_details', None)
    counts = {}
    for source, keys in ((usage, ('input_tokens', 'output_tokens', 'total_tokens')),
                         (inputs, ('cached_tokens', 'cache_write_tokens')),
                         (outputs, ('reasoning_tokens',))):
        for key in keys:
            value = getattr(source, key, None)
            if type(value) is int and value >= 0:
                counts[key] = value
    return counts or None
