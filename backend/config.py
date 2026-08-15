"""Centralized configuration — environment variables and logging."""

import logging
import os

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
SUGGESTION_MODEL = os.getenv(
    "SUGGESTION_MODEL",
    os.getenv("GEMINI_SUGGESTION_MODEL", "gemini-3.5-flash-lite"),
)

_FALSEY = {"0", "false", "no", "off", ""}


def _flag(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() not in _FALSEY


def suggestions_enabled() -> bool:
    """Whether to spend a model call per turn on follow-up chat suggestions.

    Read at call time rather than at import so the flag can be flipped in a
    test or a deployment without reimporting the module. Every turn already
    falls back to grounded local suggestions, so switching this off costs the
    user nothing but a little variety — and saves one model call per turn,
    which matters on a free-tier key.
    """
    return _flag("SUGGESTIONS_ENABLED", True)


def setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="\033[90m%(asctime)s\033[0m %(levelname)s \033[1m%(name)s\033[0m  %(message)s",
        datefmt="%H:%M:%S",
    )
