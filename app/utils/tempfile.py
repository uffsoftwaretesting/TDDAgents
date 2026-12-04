from __future__ import annotations

import hashlib
import os
import tempfile
import uuid


def generate_temp_file_path(prefix: str = "tddagents-prompt", extension: str = ".md", *,
                            content_hash: str | None = None) -> str:
    identifier = (hashlib.sha256(content_hash.encode("utf-8")).hexdigest()[:16] if content_hash
                  else str(uuid.uuid4()))
    return os.path.join(tempfile.gettempdir(), f"{prefix}-{identifier}{extension}")


__all__ = ["generate_temp_file_path"]
