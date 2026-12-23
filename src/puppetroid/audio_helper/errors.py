class Broken(Exception):
    pass


class Stuck(Broken):
    pass


class Refused(Exception):
    pass


class Busy(Refused):
    pass
