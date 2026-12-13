from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from openai import OpenAIError

from app.ai.task_generation import AzureTaskGenerator, GenerationUnavailable, SCHEMA_CONTEXT
from app.ai.task_proposal import Question
from app.ai.text_sql_config import TextSqlConfigurationError, TextSqlSettings


def settings():
    return TextSqlSettings(api_key='private-key', model='deployment',endpoint='https://example.openai.azure.com/')


def response(text='{}', status='completed', kind='output_text'):
    return SimpleNamespace(status=status, output_text=text,
                           output=[SimpleNamespace(type='message',content=[SimpleNamespace(type=kind,text=text)])])


def test_private_configuration_names_precedence_and_no_demo_fallback(root_env_path):
    root_env_path.write_text("GW_AZURE_OPENAI_KEY=file-key\nGW_AZURE_OPENAI_MODEL=file-model\nGW_AZURE_ENDPOINT=https://example.openai.azure.com/\nGW_AZURE_RESOURCE=example\n")
    config=TextSqlSettings.from_environment({'GW_AZURE_OPENAI_MODEL':'process-model'})
    assert config.api_key.get_secret_value()=='file-key' and config.model=='process-model'
    assert config.base_url=='https://example.openai.azure.com/openai/v1/'
    assert 'file-key' not in repr(config)
    with pytest.raises(TextSqlConfigurationError) as exc:
        TextSqlSettings.from_environment({'GW_AZURE_OPENAI_KEY':''})
    assert 'file-key' not in str(exc.value)
    root_env_path.write_text('OPENAI_API_KEY=answer-key\nOPENAI_MODEL=answer-model\n')
    with pytest.raises(TextSqlConfigurationError):
        TextSqlSettings.from_environment({})


@pytest.mark.parametrize('endpoint', ['http://example.openai.azure.com/',
    'https://example.org/','https://example.openai.azure.com.evil.org/',
    'https://key@example.openai.azure.com/','https://example.openai.azure.com/?api-key=secret',
    'https://example.openai.azure.com/openai/v1/','https://example.openai.azure.com/#fragment'])
def test_invalid_endpoint_never_constructs_transport(root_env_path,endpoint):
    with pytest.raises(TextSqlConfigurationError) as exc:
        TextSqlSettings.from_environment({'GW_AZURE_OPENAI_KEY':'secret',
            'GW_AZURE_OPENAI_MODEL':'deployment','GW_AZURE_ENDPOINT':endpoint})
    assert endpoint not in str(exc.value)


def install_client(monkeypatch, reply):
    import app.ai.task_generation as transport
    factory=MagicMock()
    client=factory.return_value.__enter__.return_value
    client.responses.create.side_effect=[reply]
    monkeypatch.setattr(transport,'OpenAI',factory)
    return factory,client


def test_transport_payload_bounds_and_sanitized_repair(monkeypatch):
    factory,client=install_client(monkeypatch,response())
    result=AzureTaskGenerator(settings()).generate(Question(question='Show task records'),repair=True,timeout=4.5)
    assert result==b'{}'
    assert factory.call_args.kwargs['timeout']==4.5 and factory.call_args.kwargs['max_retries']==0
    args=client.responses.create.call_args.kwargs
    assert args['store'] is False and args['max_output_tokens']==512
    assert args['model']=='deployment'
    assert args['text']=={'format':{'type':'json_object'}}
    assert len(SCHEMA_CONTEXT)<2000
    assert [m['role'] for m in args['input']]==['system','user','system']
    assert args['input'][1]['content']=='Show task records'
    assert 'invalid_proposal' in args['input'][2]['content']
    for forbidden in ['private-key','employee_fname','supervisor_id','source_ids','raw error']:
        assert forbidden not in str(args['input'])


@pytest.mark.parametrize('reply', [response(status='incomplete'),response('x'*4097),
    response(kind='refusal'),response(''),OpenAIError('private raw error')])
def test_failures_do_not_leak_model_or_api_errors(monkeypatch,reply):
    _,client=install_client(monkeypatch,reply)
    with pytest.raises(GenerationUnavailable) as exc:
        AzureTaskGenerator(settings()).generate(Question(question='Show tasks'),repair=False,timeout=10)
    assert 'private raw error' not in str(exc.value)
    assert client.responses.create.call_count==1


@pytest.mark.parametrize('transport', ['controller', 'generator'])
def test_reasoning_metadata_is_ignored_without_aggregating_messages(monkeypatch, transport):
    from app.ai.alpha_transport import AzureController
    text = '{"action":{"kind":"final","outcome":"unsupported","sections":[],"discussion_questions":[],"data_gaps":["Unsupported"]}}'
    reply = response(text)
    reply.output.insert(0, SimpleNamespace(type='reasoning'))
    factory = MagicMock()
    factory.return_value.__enter__.return_value.responses.create.return_value = reply
    if transport == 'controller':
        monkeypatch.setattr('app.ai.alpha_transport.OpenAI', factory)
        assert b'unsupported' in AzureController(settings()).turn({}, timeout=3)
    else:
        monkeypatch.setattr('app.ai.task_generation.OpenAI', factory)
        assert AzureTaskGenerator(settings()).generate(Question(question='Tasks'), repair=False, timeout=3) == text.encode()
    reply.output.append(reply.output[-1])
    with pytest.raises(GenerationUnavailable) as error:
        if transport == 'controller':
            AzureController(settings()).turn({}, timeout=3)
        else:
            AzureTaskGenerator(settings()).generate(Question(question='Tasks'), repair=False, timeout=3)
    assert error.value.reason == 'model_response_shape'
