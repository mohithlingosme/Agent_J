"""Keep Windows awake for the duration of a long run.

``powercfg`` settings stop *idle* sleep. This is the second layer: while a process
holds ``ES_SYSTEM_REQUIRED``, Windows will not enter idle sleep even if another
policy or a Modern Standby transition tries to. The request is per-thread and is
cleared when the context exits or the process dies.

The display is deliberately not kept on: it is not needed for inference and keeping
it lit only adds heat and power draw.
"""

from __future__ import annotations

import ctypes
import os
from typing import Callable

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002

Setter = Callable[[int], bool]


def _set_thread_execution_state(flags: int) -> bool:
    if os.name != "nt":
        return False
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.SetThreadExecutionState.argtypes = [ctypes.c_uint]
        kernel32.SetThreadExecutionState.restype = ctypes.c_uint
        previous = kernel32.SetThreadExecutionState(flags)
    except (AttributeError, OSError) as exc:
        raise OSError(f"SetThreadExecutionState failed: {exc}") from exc
    if previous == 0:
        raise OSError(ctypes.get_last_error(), "SetThreadExecutionState returned 0")
    return True


class KeepAwake:
    """Context manager around ``SetThreadExecutionState``.

    ``setter`` is injectable so the behaviour is testable without touching the
    real Windows execution state.
    """

    def __init__(self, setter: Setter | None = None) -> None:
        self._setter = setter or _set_thread_execution_state
        self.active = False

    def __enter__(self) -> "KeepAwake":
        self.active = bool(self._setter(ES_CONTINUOUS | ES_SYSTEM_REQUIRED))
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        try:
            self._setter(ES_CONTINUOUS)
        except OSError:
            pass
        finally:
            self.active = False
        return False
