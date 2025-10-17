"""Session state handling for interactive conversations."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from uuid import uuid4


@dataclass
class SessionState:
    """Track conversation context and last generation output."""

    session_id: str = field(default_factory=lambda: uuid4().hex)
    messages: List[Dict[str, str]] = field(default_factory=list)
    last_output: Optional[str] = None
    last_template_id: Optional[str] = None
    last_parameters: Dict[str, Any] = field(default_factory=dict)
    last_model: Optional[str] = None
    log_enabled: bool = True

    def add_user_message(self, content: str) -> None:
        self.messages.append({"role": "user", "content": content})

    def add_assistant_message(self, content: str) -> None:
        self.messages.append({"role": "assistant", "content": content})

    def clear(self) -> None:
        self.messages.clear()
        self.last_output = None
        self.last_template_id = None
        self.last_parameters.clear()
        self.last_model = None

    def update_last_result(
        self,
        output: str,
        template_id: Optional[str],
        parameters: Dict[str, Any],
        model: Optional[str],
    ) -> None:
        self.last_output = output
        self.last_template_id = template_id
        self.last_parameters = dict(parameters)
        self.last_model = model

    def has_history(self) -> bool:
        return bool(self.messages)
