from __future__ import annotations

import os
from collections.abc import Mapping

ESC = "\x1b"
BEL = "\x07"
SEP = ";"
OSC_PREFIX = ESC + "]"
ST = ESC + "\\"

OSC_ITERM2 = 9
OSC_KITTY = 99
OSC_GHOSTTY = 777


def osc(*parts: str | int, terminal: str | None = None) -> str:
    terminator = ST if terminal == "kitty" else BEL
    return f"{OSC_PREFIX}{SEP.join(str(p) for p in parts)}{terminator}"


def wrap_for_multiplexer(sequence: str, environ: Mapping[str, str] | None = None) -> str:
    env = os.environ if environ is None else environ
    if env.get("TMUX"):
        escaped = sequence.replace(ESC, ESC + ESC)
        return f"{ESC}Ptmux;{escaped}{ESC}\\"
    if env.get("STY"):
        return f"{ESC}P{sequence}{ESC}\\"
    return sequence


__all__ = ["BEL", "ESC", "OSC_GHOSTTY", "OSC_ITERM2", "OSC_KITTY", "OSC_PREFIX", "SEP", "ST", "osc",
           "wrap_for_multiplexer"]
