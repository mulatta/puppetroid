import ctypes
import os
import signal
import sys
from pathlib import Path

PTRACE_SEIZE, PTRACE_INTERRUPT = 0x4206, 0x4207

pid, name = sys.argv[1:]
libc = ctypes.CDLL(None, use_errno=True)
libc.ptrace.argtypes = [ctypes.c_long, ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p]
for task in Path(f"/proc/{pid}/task").iterdir():
    if (task / "comm").read_text().strip() == name:
        for request in (PTRACE_SEIZE, PTRACE_INTERRUPT):
            if libc.ptrace(request, int(task.name), None, None) < 0:
                raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))
        print("frozen", flush=True)
        signal.alarm(5)
        signal.pause()
raise SystemExit(f"no thread {name}")
