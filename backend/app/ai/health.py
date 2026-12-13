"""Connectivity probe for the configured conversation model."""
from typing import Literal

from openai import OpenAI, OpenAIError

from ..config import Settings
from .text_sql_config import TextSqlConfigurationError, TextSqlSettings


ModelStatus = Literal["ok", "disabled", "unconfigured", "unavailable"]


def check_model(settings: Settings) -> ModelStatus:
    base_url = None
    if settings.orchestration_alpha:
        try:
            azure = TextSqlSettings.from_environment()
        except TextSqlConfigurationError:
            return "unconfigured"
        key, model, base_url = azure.api_key, azure.model, azure.base_url
    elif settings.assistant_mode == "simulated":
        return "disabled"
    elif not settings.openai_api_key:
        return "unconfigured"
    else:
        key, model = settings.openai_api_key, settings.openai_model

    try:
        with OpenAI(api_key=key.get_secret_value(), base_url=base_url,
                    timeout=10, max_retries=0) as client:
            response = client.responses.create(
                model=model, input="Reply OK.", max_output_tokens=16, store=False,
            )
        # A reasoning model can use the entire probe budget before emitting text.
        if response.status == "completed" or (
            response.status == "incomplete" and response.incomplete_details
            and response.incomplete_details.reason == "max_output_tokens"
        ):
            return "ok"
    except (OpenAIError, ValueError):
        pass
    return "unavailable"
