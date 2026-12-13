from unittest.mock import MagicMock

from app.ai import inspect_text_sql as cli


PROPOSAL = b'{"operation":"task_records","status":"Suspended","completed_from":null,"completed_through":null,"order":"latest_created"}'


def configure(monkeypatch, *, response=PROPOSAL, automatic=False):
    db = MagicMock()
    connection = db.read.return_value.__enter__.return_value
    settings = MagicMock()
    settings.mappings.return_value.one.return_value = dict(read_only='on',statement_timeout='2s',lock_timeout='2s')
    scope = MagicMock()
    scope.mappings.return_value.all.return_value = [{'employee_id':70}]
    rows = MagicMock()
    rows.mappings.return_value.all.return_value = [dict(employee_id=70,id=1,label='private record label',
                                                       status='Suspended',date=None)]
    responses = [settings,scope,settings,rows]
    if automatic:
        responses.insert(0,MagicMock(scalar_one_or_none=lambda:70))
    connection.execute.side_effect = responses
    generator = MagicMock()
    generator.generate.return_value = response
    monkeypatch.setattr(cli,'Database',lambda config:db)
    monkeypatch.setattr(cli.Settings,'from_environment',lambda:object())
    monkeypatch.setattr(cli.TextSqlSettings,'from_environment',lambda:object())
    monkeypatch.setattr(cli,'AzureTaskGenerator',lambda config:generator)
    return db,connection,generator


def test_user_question_runs_node_and_displays_actual_compilation(monkeypatch,capsys):
    db,connection,generator=configure(monkeypatch)
    assert cli.main(['--question','Show suspended tasks','--subject-id','70'])==0
    output=capsys.readouterr().out
    assert 'Calling configured Azure LLM...' in output and 'Model response received.' in output
    assert 'Model calls: 1' in output and 'Outcome: success' in output
    assert 'Validated LLM proposal:' in output and '"status": "Suspended"' in output
    executed_sql,executed_params=connection.execute.call_args.args
    assert str(executed_sql) in output
    assert '"task_status": "Suspended"' in output
    assert executed_params['task_status']=='Suspended' and executed_params['subject_id']==70
    assert generator.generate.call_args.args[0].question=='Show suspended tasks'
    assert 'private record label' not in output
    db.close.assert_called_once()


def test_prompt_and_automatic_subject_still_reauthorize(monkeypatch,capsys):
    db,connection,generator=configure(monkeypatch,automatic=True)
    monkeypatch.setattr('builtins.input',lambda prompt:'Show suspended tasks')
    assert cli.main([])==0
    assert connection.execute.call_count==5  # Selection, then normal scope + retrieval boundaries.
    assert generator.generate.call_count==1
    assert 'subject: 70' in capsys.readouterr().out


def test_unsupported_question_displays_gap_without_sql(monkeypatch,capsys):
    db,connection,generator=configure(monkeypatch,response=b'{"operation":"unsupported","gap":"source_not_supported"}')
    assert cli.main(['-q','Show training records','--subject-id','70'])==0
    output=capsys.readouterr().out
    assert 'Outcome: unsupported' in output and 'source_not_supported' in output
    assert 'Evidence SQL' not in output and connection.execute.call_count==2


def test_denied_subject_makes_no_model_call_or_sql_display(monkeypatch,capsys):
    db,connection,generator=configure(monkeypatch)
    assert cli.main(['-q','Show tasks','--subject-id','60'])==1
    output=capsys.readouterr().out
    assert 'Model calls: 0' in output and 'Outcome: denied' in output
    assert 'Evidence SQL' not in output
    generator.generate.assert_not_called()
    connection.execute.assert_not_called()


def test_invalid_question_does_not_read_private_configuration(monkeypatch,capsys):
    loader=MagicMock()
    monkeypatch.setattr(cli.TextSqlSettings,'from_environment',loader)
    assert cli.main(['-q',' '])==1
    loader.assert_not_called()
    assert 'nonblank question' in capsys.readouterr().out
