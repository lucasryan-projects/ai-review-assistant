"""Shared availability policy for the demo assistants."""
from ..config import Settings
from ..services.access import DemoError


CONNECTION_ERROR_MESSAGE = (
    'The AI assistant could not connect to the language model. '
    'No AI response was generated. Please try again.'
)
RESPONSE_ERROR_MESSAGE = (
    'The AI assistant could not return a valid response from the language model. '
    'Please try again.'
)


def require_live_assistant(settings: Settings) -> None:
    if settings.assistant_mode != 'openai' or not settings.openai_api_key:
        raise DemoError(
            503, 'assistant_unavailable',
            'The AI assistant is unavailable because a language model connection '
            'is not configured or enabled. Your question was not sent. '
            'Please contact the demo administrator.',
        )
