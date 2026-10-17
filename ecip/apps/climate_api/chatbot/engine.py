"""
Chatbot engine — single entry point for all chatbot interactions.

Responsibilities:
- Parse user intent
- Route to the correct skill
- Return a structured response
"""


class ChatEngine:
    """Main chatbot engine."""

    def __init__(self):
        self.skills = []  # register skill instances here

    def handle(self, message: str, context: dict | None = None) -> dict:
        """Process a user message and return a response dict."""
        # TODO: implement intent routing
        return {"reply": "Not yet implemented.", "sources": []}
