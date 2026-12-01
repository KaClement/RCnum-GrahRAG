"""What the server says to visitors (errors, limits, refusals), in the interface languages.

The answers themselves are written by the model in the requested language (see loop.answer_language).
"""

from __future__ import annotations

from typing import Literal

Language = Literal["fr", "en"]
LANGUAGES: tuple[Language, ...] = ("fr", "en")

_MESSAGES: dict[str, dict[Language, str]] = {
    "refusal": {
        "fr": "Je ne peux pas répondre à cette question.",
        "en": "I cannot answer this question.",
    },
    "busy": {
        "fr": "L'assistant est très sollicité. Réessayez dans quelques minutes.",
        "en": "The assistant is very busy. Try again in a few minutes.",
    },
    "busy_now": {
        "fr": "L'assistant est très sollicité. Réessayez dans un instant.",
        "en": "The assistant is very busy. Try again in a moment.",
    },
    "invalid_tool_call": {
        "fr": "Le modèle a produit un appel d'outil invalide. Réessayez.",
        "en": "The model produced an invalid tool call. Try again.",
    },
    "truncated": {
        "fr": "La réponse du modèle a été tronquée. Reformulez la question.",
        "en": "The model's answer was cut off. Rephrase the question.",
    },
    "max_steps": {
        "fr": "Nombre maximal d'étapes atteint sans réponse.",
        "en": "Maximum number of steps reached without an answer.",
    },
    "question_length": {
        "fr": "La question doit faire entre 1 et {n} caractères.",
        "en": "The question must be between 1 and {n} characters long.",
    },
    "rate_limit": {
        "fr": "Trop de questions en peu de temps. Réessayez dans une minute.",
        "en": "Too many questions in a short time. Try again in a minute.",
    },
    "daily_limit": {
        "fr": "Le nombre de questions autorisé pour aujourd'hui est atteint. Revenez demain.",
        "en": "Today's question allowance has been reached. Come back tomorrow.",
    },
    "not_configured": {
        "fr": "Le service de langage n'est pas configuré (clé API absente ou invalide).",
        "en": "The language service is not configured (missing or invalid API key).",
    },
    "unavailable": {
        "fr": "Le service de langage est momentanément indisponible.",
        "en": "The language service is temporarily unavailable.",
    },
    "unreachable": {
        "fr": "Le service de langage est injoignable.",
        "en": "The language service cannot be reached.",
    },
    "internal": {
        "fr": "Une erreur interne est survenue.",
        "en": "An internal error occurred.",
    },
}


def message(key: str, language: str | None = "fr", **values: object) -> str:
    text = _MESSAGES[key]["en" if language == "en" else "fr"]
    return text.format(**values) if values else text
