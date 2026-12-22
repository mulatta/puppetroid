import ctypes
import os
import sys
from pathlib import Path

FRAME, SAMPLES = 57, 240

sbc = ctypes.CDLL(os.environ["LIBSBC"])
sbc.sbc_decode.argtypes = [
    ctypes.c_void_p,
    ctypes.c_char_p,
    ctypes.c_size_t,
    ctypes.c_char_p,
    ctypes.c_size_t,
    ctypes.POINTER(ctypes.c_size_t),
]
state = ctypes.create_string_buffer(1024)
sbc.sbc_init_msbc(state, ctypes.c_ulong(0))

coded = Path(sys.argv[1]).read_bytes()
with Path(sys.argv[2]).open("wb") as decoded:
    for at in range(0, len(coded), FRAME):
        samples = ctypes.create_string_buffer(SAMPLES)
        written = ctypes.c_size_t()
        frame = coded[at : at + FRAME]
        sbc.sbc_decode(state, frame, FRAME, samples, SAMPLES, written)
        decoded.write(samples.raw)
