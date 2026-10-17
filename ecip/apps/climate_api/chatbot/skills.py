"""
Chatbot skills — one skill per domain capability.

Each skill class should implement:
    can_handle(message, context) -> bool
    execute(message, context)    -> dict
"""


class BaseSkill:
    """Abstract base for chatbot skills."""

    def can_handle(self, message: str, context: dict) -> bool:
        raise NotImplementedError

    def execute(self, message: str, context: dict) -> dict:
        raise NotImplementedError


# TODO: add domain-specific skill subclasses here
