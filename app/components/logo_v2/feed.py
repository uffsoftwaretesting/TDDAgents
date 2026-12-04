from __future__ import annotations

from dataclasses import dataclass

from rich.cells import cell_len
from rich.text import Text

from app.components.design_system import theme


@dataclass(frozen=True)
class FeedLine:
    text: str


@dataclass(frozen=True)
class FeedConfig:
    title: str
    lines: tuple[FeedLine, ...]

    def plain(self) -> str:
        return "\n".join([self.title, *(line.text for line in self.lines)])


def calculate_feed_width(config: FeedConfig) -> int:
    return max([cell_len(config.title), *(cell_len(line.text) for line in config.lines)])


def feed_renderable(config: FeedConfig) -> Text:
    text = Text()
    text.append(config.title, style=f"bold {theme.BRAND}")
    for line in config.lines:
        text.append("\n")
        text.append(line.text, style=theme.TEXT)
    return text


__all__ = ["FeedConfig", "FeedLine", "calculate_feed_width", "feed_renderable"]
