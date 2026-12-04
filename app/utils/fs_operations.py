from __future__ import annotations

import os
import shutil


def rm(path: str, *, recursive: bool = False, force: bool = False) -> None:
    if not os.path.lexists(path):
        if force:
            return
        raise FileNotFoundError(2, "No such file or directory", path)
    if os.path.isdir(path) and not os.path.islink(path):
        if not recursive:
            raise IsADirectoryError(21, "Is a directory", path)
        shutil.rmtree(path)
        return
    os.unlink(path)


__all__ = ["rm"]
