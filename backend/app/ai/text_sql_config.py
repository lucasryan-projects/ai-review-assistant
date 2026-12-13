"""Private application-model configuration, independent of the demo adapter."""
import os
from collections.abc import Mapping
from urllib.parse import urlsplit

from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator

from .. import config


class TextSqlConfigurationError(ValueError):
    """Safe configuration error; never includes a private value."""


class TextSqlSettings(BaseModel):
    model_config = ConfigDict(frozen=True, hide_input_in_errors=True, extra='forbid')
    api_key: SecretStr = Field(repr=False)
    model: str = Field(min_length=1, max_length=200, repr=False)
    endpoint: str = Field(repr=False)

    @field_validator('api_key')
    @classmethod
    def key_present(cls, value):
        if not value.get_secret_value().strip():
            raise ValueError('missing_key')
        return value

    @field_validator('model')
    @classmethod
    def model_present(cls, value):
        if value != value.strip() or not value:
            raise ValueError('invalid_model')
        return value

    @field_validator('endpoint')
    @classmethod
    def azure_root(cls, value):
        parts = urlsplit(value)
        if (value != value.strip() or parts.scheme != 'https' or not parts.hostname
                or not parts.hostname.endswith(('.openai.azure.com', '.services.ai.azure.com'))
                or parts.port not in (None, 443) or parts.username or parts.password
                or parts.path not in ('', '/') or parts.query or parts.fragment):
            raise ValueError('invalid_azure_endpoint')
        return value.rstrip('/')

    @property
    def base_url(self) -> str:
        return self.endpoint + '/openai/v1/'

    @classmethod
    def from_environment(cls, environment: Mapping[str, str] | None = None):
        environment = os.environ if environment is None else environment
        try:
            file_values = dotenv_values(config.ROOT_ENV_PATH, interpolate=False)
            def setting(name):
                return environment.get(name, file_values.get(name))
            return cls(api_key=setting('GW_AZURE_OPENAI_KEY'),
                       model=setting('GW_AZURE_OPENAI_MODEL'),
                       endpoint=setting('GW_AZURE_ENDPOINT'))
        except (OSError, UnicodeError, ValidationError, ValueError):
            raise TextSqlConfigurationError(
                'Configure GW_AZURE_OPENAI_KEY, GW_AZURE_OPENAI_MODEL and '
                'GW_AZURE_ENDPOINT privately; endpoint must be an HTTPS Azure resource root.'
            ) from None
