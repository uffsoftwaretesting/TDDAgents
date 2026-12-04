from __future__ import annotations

import os
from pathlib import Path

from rich.box import MINIMAL, ROUNDED
from rich.cells import cell_len
from rich.console import Group, RenderableType
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

from app.components.design_system import theme
from app.components.design_system.rich_render import plain_text, to_ansi
from app.components.logo_v2.feed import FeedConfig, feed_renderable
from app.components.spinner.spinner import STATUS_GLYPH
from app.constants.product import VERSION

PRODUCT_NAME = "TDDAgents"
BRAND_COLOR = theme.BRAND
DEFAULT_WIDTH = 80
HELP_HINT = "/help for commands"
HORIZONTAL_MIN_COLUMNS = 70
LEFT_PADDING = 4
MIN_FEED_WIDTH = 30
MIN_LEFT_WIDTH = 20
PANEL_CHROME = 2 + 4
COLUMNS_CHROME = 1 + 1 + 1


def display_folder(folder: str | Path, home: str | Path | None = None) -> str:
    path = str(folder)
    home_dir = str(home if home is not None else Path.home())
    if path == home_dir:
        return "~"
    return "~" + path[len(home_dir):] if path.startswith(home_dir + os.sep) else path


def calculate_optimal_left_width(lines: list[str]) -> int:
    return max(MIN_LEFT_WIDTH, *(cell_len(line) for line in lines)) + LEFT_PADDING


def left_column_width(lines: list[str], width: int) -> int | None:
    if width < HORIZONTAL_MIN_COLUMNS:
        return None
    room = width - PANEL_CHROME - COLUMNS_CHROME - MIN_FEED_WIDTH
    left = min(calculate_optimal_left_width(lines), room)
    return left if left >= MIN_LEFT_WIDTH else None


def render_logo(model: str, folder: str | Path, *, width: int = DEFAULT_WIDTH, color: bool = True,
                home: str | Path | None = None, feed: FeedConfig | None = None) -> str:
    lines = [f"{STATUS_GLYPH}  {PRODUCT_NAME}", f"{model} · Red → Green → Refactor", display_folder(folder, home),
             HELP_HINT]
    logo = Text()
    logo.append(f"{lines[0]}\n", style=f"bold {BRAND_COLOR}")
    logo.append(f"{lines[1]}\n", style=theme.TEXT)
    logo.append(f"{lines[2]}\n\n", style=theme.TEXT)
    logo.append(lines[3], style=theme.TEXT)
    logo.overflow = "fold"
    body: RenderableType = logo
    left = left_column_width(lines, width) if feed is not None else None
    if feed is not None and left is not None:
        columns = Table(box=MINIMAL, show_header=False, show_edge=False, border_style=BRAND_COLOR,
                        padding=(0, 1), pad_edge=False, expand=True)
        columns.add_column(width=left)
        columns.add_column(ratio=1)
        columns.add_row(logo, feed_renderable(feed))
        body = columns
    elif feed is not None:
        body = Group(logo, Rule(style=BRAND_COLOR), feed_renderable(feed))
    panel = Panel(body, box=ROUNDED, title=f" {PRODUCT_NAME} v{VERSION} ", title_align="left",
                  border_style=BRAND_COLOR, padding=(1, 2), width=width)
    styled = to_ansi(panel, width)
    return styled if color else plain_text(styled)


__all__ = ["BRAND_COLOR", "DEFAULT_WIDTH", "HELP_HINT", "HORIZONTAL_MIN_COLUMNS", "MIN_FEED_WIDTH",
           "PRODUCT_NAME", "calculate_optimal_left_width", "display_folder", "left_column_width", "render_logo"]
