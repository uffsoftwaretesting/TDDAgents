from __future__ import annotations

from typing import Final

from app.utils.plugins.schemas import GithubMarketplaceSource

OFFICIAL_MARKETPLACE_SOURCE: Final[GithubMarketplaceSource] = {
    "source": "github",
    "repo": "anthropics/claude-plugins-official",
}

OFFICIAL_MARKETPLACE_NAME: Final = "claude-plugins-official"

__all__ = ["OFFICIAL_MARKETPLACE_NAME", "OFFICIAL_MARKETPLACE_SOURCE"]
