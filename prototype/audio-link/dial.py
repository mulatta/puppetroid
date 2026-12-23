import ctypes
import mmap
import os
import socket
import struct
import sys
import time

STREAM = (31, socket.SOCK_STREAM, 3)
LIBC = ctypes.CDLL(None, use_errno=True)


def call(number, *args):
    result = LIBC.syscall(number, *args)
    if result < 0:
        raise OSError(ctypes.get_errno(), "io_uring")
    return result


def from_uring():
    params = ctypes.create_string_buffer(120)
    ring = call(425, 1, params)
    try:
        tail, array = (
            struct.unpack_from("I", params, 44)[0],
            struct.unpack_from("I", params, 64)[0],
        )
        done = struct.unpack_from("I", params, 100)[0]
        rings = mmap.mmap(ring, 4096)
        entries = mmap.mmap(ring, 4096, offset=0x10000000)
        family, kind, protocol = STREAM
        entries[:64] = struct.pack(
            "BBHiQQI", 45, 0, 0, family, kind, 0, protocol
        ).ljust(64, b"\0")
        struct.pack_into("I", rings, array, 0)
        struct.pack_into("I", rings, tail, 1)
        call(426, ring, 1, 1, 1, None, 0)
        result = struct.unpack_from("i", rings, done + 8)[0]
    finally:
        os.close(ring)
    if result < 0:
        raise OSError(-result, "io_uring's socket")
    return socket.socket(fileno=result)


def dial(way):
    with from_uring() if way == "uring" else socket.socket(*STREAM) as s:
        s.settimeout(4)
        s.connect(("00:AA:01:01:00:42", 1))
        s.send(b"ATD5550199;\r")
        return "dialed" if b"OK" in s.recv(99) else "no answer"


seen = {}
end = time.monotonic() + float(sys.argv[2])
while True:
    try:
        what = dial(sys.argv[1])
    except OSError as e:
        what = e.strerror or type(e).__name__
    seen[what] = seen.get(what, 0) + 1
    if time.monotonic() > end:
        break
    time.sleep(0.005)
print(seen)
