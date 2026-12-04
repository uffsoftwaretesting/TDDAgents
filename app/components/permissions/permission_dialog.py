from __future__ import annotations

from dataclasses import dataclass

DEFAULT_QUESTION = "Do you want to proceed?"


@dataclass(frozen=True, slots=True)
class PermissionDialog:
    title: str
    subtitle: str = ""
    body: str = ""
    description: str = ""
    explanation: str = ""
    question: str = DEFAULT_QUESTION

    def lines(self) -> list[str]:
        parts = (self.title, self.subtitle, self.body, self.description, self.explanation, self.question)
        return [part for part in parts if part]
