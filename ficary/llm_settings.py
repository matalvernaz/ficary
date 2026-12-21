"""One builder for the AI (LLM) settings, shared by every caller that
needs them: the command line, the download and export path, and the
retroactive note remover. Keeping it in one place means the provider,
model, program location or endpoint, key and per-request timeout are
resolved the same way wherever the AI is used.

For each field the order is: a value passed in (a command-line flag)
wins, then the environment variable that fits the chosen provider, then
the saved preference, then a sensible default. Claude Code is the odd
one out: it never takes a key (it uses the plan it is signed in to) and
it carries its own default model.
"""

from __future__ import annotations

import os

from . import prefs as _prefs

# The environment variable that supplies a provider's key when one was
# neither passed nor saved. Claude Code is left out on purpose: it has
# no key.
_API_KEY_ENV_VAR = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "openai-compatible": "OPENROUTER_API_KEY",
}

# What a brand-new setup talks to until the user picks a provider.
DEFAULT_PROVIDER = "ollama"

# Claude Code is handled apart from the other providers: no key, its own
# default model, and settings read from its own preference slot even when
# it is not the provider the AI settings window last saved.
CLAUDE_CODE_PROVIDER = "claude-code"


def config_from_prefs(
    prefs: _prefs.Prefs,
    *,
    provider: str | None = None,
    model: str | None = None,
    endpoint: str | None = None,
    api_key: str | None = None,
    timeout_s: int | str | None = None,
) -> dict:
    """The AI settings dict the note-strip and attribution backends take,
    built from ``prefs`` with any override winning over the saved value.

    Always returns a dict. :func:`has_model` says whether it names a
    model to talk to; a dict without one makes the AI passes do nothing,
    which is how "the user never set the AI up" is carried without
    raising.
    """
    provider = (provider or prefs.get(_prefs.KEY_LLM_PROVIDER) or DEFAULT_PROVIDER)
    chosen_model = model or prefs.get(_prefs.KEY_LLM_MODEL) or ""
    chosen_endpoint = endpoint or prefs.get(_prefs.KEY_LLM_ENDPOINT) or ""
    chosen_key = _resolve_api_key(prefs, provider, api_key)
    if provider == CLAUDE_CODE_PROVIDER:
        chosen_model, chosen_endpoint, chosen_key = _claude_code_settings(
            prefs, model, endpoint,
        )
    config = {
        "provider": provider,
        "model": chosen_model,
        "api_key": chosen_key,
        "endpoint": chosen_endpoint,
    }
    resolved_timeout = _resolve_timeout(prefs, timeout_s)
    if resolved_timeout > 0:
        config["request_timeout_s"] = resolved_timeout
    return config


def has_model(config: dict | None) -> bool:
    """Whether ``config`` names a model, so the AI passes will really run
    rather than quietly do nothing. Note removal and the audiobook check
    both no-op without one."""
    return bool(config and config.get("model"))


def _resolve_api_key(prefs: _prefs.Prefs, provider: str, override: str | None) -> str:
    """The key to use: an override first, then the provider's environment
    variable, then the saved key. Claude Code has none, and its provider
    is not in the environment-variable table."""
    if override:
        return override
    env_var = _API_KEY_ENV_VAR.get(provider)
    if env_var:
        from_env = os.environ.get(env_var, "")
        if from_env:
            return from_env
    return prefs.get(_prefs.KEY_LLM_API_KEY) or ""


def _claude_code_settings(
    prefs: _prefs.Prefs, model_override: str | None, endpoint_override: str | None,
) -> tuple[str, str, str]:
    """Model, program location and key for the Claude Code provider.

    The saved model, endpoint and key belong to whichever provider the
    AI settings window last saved. Read for Claude Code regardless, they
    could hand it "llama3.1:8b" as its model and an Ollama address as its
    program. So the main slot is used only when Claude Code is that
    provider; otherwise Claude Code's own saved slot is used, and with no
    model saved anywhere, the one a new setup starts with. There is never
    a key: Claude Code uses the plan it is signed in to.
    """
    from .claude_code import DEFAULT_MODEL

    saved_provider = (prefs.get(_prefs.KEY_LLM_PROVIDER) or "").strip()
    if saved_provider == CLAUDE_CODE_PROVIDER:
        saved_model = prefs.get(_prefs.KEY_LLM_MODEL) or ""
        saved_endpoint = prefs.get(_prefs.KEY_LLM_ENDPOINT) or ""
    else:
        model_key, _key_key, endpoint_key = _prefs.llm_provider_pref_keys(
            CLAUDE_CODE_PROVIDER
        )
        saved_model = prefs.get(model_key) or ""
        saved_endpoint = prefs.get(endpoint_key) or ""
    model = model_override or saved_model or DEFAULT_MODEL
    endpoint = endpoint_override or saved_endpoint
    return model, endpoint, ""


def _resolve_timeout(prefs: _prefs.Prefs, override: int | str | None) -> int:
    """The per-request timeout in seconds: an override first, then the
    saved preference, then 0, which tells the backend to fall back to the
    ``FICARY_LLM_TIMEOUT_S`` environment variable and then its own
    default. Never raises on bad input; a non-positive or non-numeric
    value falls through as 0."""
    if override is not None:
        try:
            value = int(override)
        except (TypeError, ValueError):
            value = 0
        if value > 0:
            return value
    try:
        pref = int(prefs.get(_prefs.KEY_LLM_REQUEST_TIMEOUT_S) or 0)
    except (TypeError, ValueError):
        pref = 0
    return pref if pref > 0 else 0
