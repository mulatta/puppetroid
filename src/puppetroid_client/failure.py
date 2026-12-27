from enum import IntEnum


class Exit(IntEnum):
    DONE = 0
    FAILED = 1
    WRONG = 2
    UNKNOWN = 3
    WAITING = 4


class Failure(Exception):
    exit: Exit | None = None
    passing = False


class WrongUse(Failure):
    exit = Exit.WRONG


class Unsure(Failure):
    exit = Exit.UNKNOWN
