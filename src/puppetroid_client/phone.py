from collections.abc import Callable
from typing import Any

from .failure import Failure, Unsure
from .http import Api, Body, NotTheApi, Unreachable

OPS = "/v1/ops"
PROTOCOL = 2

type OnEvent = Callable[[Body], None]


class Refused(Failure):
    def __init__(self, error: str, reason: str | None = None) -> None:
        super().__init__(error)
        self.reason = reason


class Cut(Unsure):
    def __init__(self, op: str, why: str) -> None:
        super().__init__(
            f"the answer to {op} did not come: {why}. Nobody knows whether it ran, so"
            " look before you repeat it"
        )


def _ignore(event: Body) -> None:
    pass


class Phone:
    def __init__(self, api: Api, ref: str | None = None) -> None:
        self.api = api
        self.ref = ref

    def ask(self, op: str, on_event: OnEvent = _ignore, /, **args: Any) -> Body:
        answer = self._answer(op, args, on_event)
        if not answer["ok"]:
            raise Refused(str(answer.get("error")), answer.get("reason"))
        result = answer.get("result")
        if not isinstance(result, dict):
            raise NotTheApi
        return result

    def greet(self) -> None:
        self._answer("hello", {}, _ignore)

    def _answer(self, op: str, args: Body, on_event: OnEvent) -> Body:
        request = {"op": op, "args": args, "protocol": PROTOCOL}
        if self.ref is not None:
            request["ref"] = self.ref
        answer: Body | None = None
        why = "the connection ended"
        try:
            with self.api.ask(OPS, request) as reply:
                for line in reply.lines():
                    if not line.endswith(b"\n"):
                        break
                    message = reply.parsed(line)
                    if "ok" in message:
                        answer = message
                    else:
                        on_event(message)
        except Unreachable as e:
            if not e.asked:
                raise
            why = e.why
        if answer is None:
            raise Cut(op, why)
        return answer
