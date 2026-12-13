from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import Settings
from app.database import Database, DatabaseUnavailable
from app.main import create_app
from app.routes import get_database


@pytest.fixture
def settings():
    return Settings(database_url=SecretStr(
        "postgresql://test_user:credential-sentinel@127.0.0.1:1/test_database"
    ))


def test_startup_health_and_shutdown_do_not_connect(settings, monkeypatch):
    database = Mock(spec=Database)
    monkeypatch.setattr("app.main.Database", lambda settings: database)
    with TestClient(create_app(settings)) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}
        database.check.assert_not_called()
        database.close.assert_not_called()
    database.close.assert_called_once_with()


@pytest.mark.parametrize("available", [True, False])
def test_database_route_with_controlled_dependency(settings, available, caplog):
    app = create_app(settings)
    database = Mock(spec=Database)
    if not available:
        database.check.side_effect = DatabaseUnavailable(
            "postgresql://test_user:credential-sentinel@private-host/test_database"
        )
    app.dependency_overrides[get_database] = lambda: database
    with TestClient(app) as client:
        response = client.get("/health/db")
        assert response.status_code == (200 if available else 503)
        assert response.json() == (
            {"status": "ok"} if available else {"detail": "Database unavailable"}
        )
        # Database failure does not change application liveness.
        assert client.get("/health").status_code == 200
    database.check.assert_called_once_with()
    for secret in ("credential-sentinel", "test_user", "private-host", "postgresql://"):
        assert secret not in response.text + caplog.text


def test_startup_uses_environment_configuration(settings, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", settings.database_url.get_secret_value())
    with TestClient(create_app()) as client:
        assert client.get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize(("mode", "expected"), [("simulated", "disabled"), ("openai", "unconfigured")])
def test_model_without_live_configuration(settings, monkeypatch, mode, expected):
    provider = Mock()
    monkeypatch.setattr("app.ai.health.OpenAI", provider)
    with TestClient(create_app(settings.model_copy(update={"assistant_mode": mode}))) as client:
        assert client.post("/health/llm").json() == {"status": expected}
    provider.assert_not_called()


@pytest.mark.parametrize("azure", [True, False])
@pytest.mark.parametrize("reachable", [True, False])
def test_model_probe_uses_active_provider(settings, monkeypatch, azure, reachable):
    from unittest.mock import MagicMock
    from openai import OpenAIError

    monkeypatch.setenv("GW_AZURE_OPENAI_KEY", "azure-test")
    monkeypatch.setenv("GW_AZURE_OPENAI_MODEL", "azure-deployment")
    monkeypatch.setenv("GW_AZURE_ENDPOINT", "https://example.openai.azure.com")
    provider = MagicMock()
    monkeypatch.setattr("app.ai.health.OpenAI", provider)
    generate = provider.return_value.__enter__.return_value.responses.create
    generate.return_value.status = "completed"
    if not reachable:
        generate.side_effect = OpenAIError("private provider details")
    settings = settings.model_copy(update={
        "orchestration_alpha": azure, "assistant_mode": "openai",
        "openai_api_key": SecretStr("openai-test"),
    })
    with TestClient(create_app(settings)) as client:
        result = client.post("/health/llm")
        assert result.status_code == (200 if reachable else 503)
        assert result.json() == ({"status": "ok"} if reachable else {"detail": "LLM unavailable"})
    assert generate.call_args.kwargs["model"] == ("azure-deployment" if azure else settings.openai_model)
    assert provider.call_args.kwargs["base_url"] == ("https://example.openai.azure.com/openai/v1/" if azure else None)
