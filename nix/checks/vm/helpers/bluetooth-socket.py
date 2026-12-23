import ctypes
import json
import mmap
import os
import socket
import struct

FAMILY, KIND, PROTOCOL = 31, socket.SOCK_STREAM, 3
SETUP, ENTER, OP_SOCKET = 425, 426, 45
LIBC = ctypes.CDLL(None, use_errno=True)


def call(number, *args):
    result = LIBC.syscall(number, *args)
    if result < 0:
        raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))
    return result


def ordinary():
    socket.socket(FAMILY, KIND, PROTOCOL).close()


def through_io_uring():
    params = ctypes.create_string_buffer(120)
    ring = call(SETUP, 1, params)
    tail, array, done = (struct.unpack_from("I", params, at)[0] for at in (44, 64, 100))
    rings = mmap.mmap(ring, 4096)
    entries = mmap.mmap(ring, 4096, offset=0x10000000)
    entry = struct.pack("BBHiQQI", OP_SOCKET, 0, 0, FAMILY, KIND, 0, PROTOCOL)
    entries[:64] = entry.ljust(64, b"\0")
    struct.pack_into("I", rings, array, 0)
    struct.pack_into("I", rings, tail, 1)
    call(ENTER, ring, 1, 1, 1, None, 0)
    result = struct.unpack_from("i", rings, done + 8)[0]
    if result < 0:
        raise OSError(-result, os.strerror(-result))


tried = {}
for name, way in (("socket", ordinary), ("io_uring", through_io_uring)):
    try:
        way()
        tried[name] = "opened"
    except OSError as e:
        tried[name] = e.strerror
print(json.dumps(tried))
