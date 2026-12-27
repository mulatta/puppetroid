from enum import IntEnum


class Exit(IntEnum):
    DONE = 0
    FAILED = 1


class Failure(Exception):
    pass
