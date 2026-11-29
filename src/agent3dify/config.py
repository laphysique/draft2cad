from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any


DEFAULT_SUPERVISOR_MODEL = "openai:gpt-5"
DEFAULT_BUILDER_MODEL = "google_genai:gemini-3.1-pro-preview"
DEFAULT_VERIFIER_MODEL = "google_genai:gemini-3-flash-preview"

MODEL_SETTINGS_ENV_VAR = "MODEL_SETTINGS"


def _read_env_var(name: str, default: str | None = None) -> str | None:
    return os.environ.get(name, default)


def model_settings(model: str) -> dict[str, Any]:
    """Extra keyword arguments for init_chat_model, read from MODEL_SETTINGS.

    MODEL_SETTINGS is a JSON object. Each key is a provider prefix (such as
    "ollama") or a full model name (such as "ollama:qwen3.5:27b"); each value is
    the keyword arguments for that provider or model, for example
    {"ollama": {"num_ctx": 32768}, "anthropic:claude-sonnet-5-5": {"max_tokens": 16000}}.
    Provider settings apply first; settings for the exact model name override them.
    """
    raw = _read_env_var(MODEL_SETTINGS_ENV_VAR)
    if not raw or not raw.strip():
        return {}
    try:
        table = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{MODEL_SETTINGS_ENV_VAR} is not valid JSON: {exc}") from exc
    if not isinstance(table, dict):
        raise ValueError(f"{MODEL_SETTINGS_ENV_VAR} must be a JSON object keyed by provider or model name.")

    settings: dict[str, Any] = {}
    provider, separator, _ = model.partition(":")
    for key in ((provider,) if separator else ()) + (model,):
        value = table.get(key)
        if value is None:
            continue
        if not isinstance(value, dict):
            raise ValueError(f"{MODEL_SETTINGS_ENV_VAR}[{key!r}] must be a JSON object of keyword arguments.")
        settings.update(value)
    return settings

@dataclass(frozen=True, slots=True)
class AgentModels:
    supervisor: str = DEFAULT_SUPERVISOR_MODEL
    view_detector: str | None = None
    builder: str | None = None
    verifier: str | None = None

    @classmethod
    def from_env(cls) -> AgentModels:
        return cls(
            supervisor=(
                _read_env_var("SUPERVISOR_MODEL")
                or _read_env_var("AGENT_MODEL")
                or DEFAULT_SUPERVISOR_MODEL
            ),
            view_detector=_read_env_var("VIEW_DETECTOR_MODEL"),
            builder=(
                _read_env_var("BUILDER_MODEL")
                or _read_env_var("MODELER_MODEL")
                or DEFAULT_BUILDER_MODEL
            ),
            verifier=_read_env_var("VERIFIER_MODEL", DEFAULT_VERIFIER_MODEL),
        )

    def with_overrides(
        self,
        *,
        supervisor: str | None = None,
        view_detector: str | None = None,
        builder: str | None = None,
        verifier: str | None = None,
        modeler: str | None = None,
    ) -> AgentModels:
        return AgentModels(
            supervisor=supervisor or self.supervisor,
            view_detector=view_detector if view_detector is not None else self.view_detector,
            builder=builder if builder is not None else modeler if modeler is not None else self.builder,
            verifier=verifier if verifier is not None else self.verifier,
        )

    def view_detector_model(self) -> str:
        return self.view_detector or self.supervisor

    def builder_model(self) -> str:
        return self.builder or self.supervisor

    def verifier_model(self) -> str:
        return self.verifier or self.supervisor
