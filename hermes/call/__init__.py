import asyncio
import contextvars
import json
import logging
import threading
import uuid
from concurrent.futures import CancelledError, Future
from contextlib import nullcontext
from dataclasses import dataclass
from functools import partial
from typing import Any

from gateway.session_context import get_session_env

from .adapter import NAME, CallAdapter, Missing, read_keys, resident_at
from .call import LINE, Outcome, Talk, carry
from .line import Feed, line_of_one_call
from .number import plain, shown
from .resident import Resident, listed
from .settings import Settings, Unset, read
from .voice import reason

__all__ = ["register"]

log = logging.getLogger(__name__)

TOOLSET = "puppetroid-call"
LIST = "puppetroid-call-list"
NOWHERE = ("nowhere",)


@dataclass(frozen=True, slots=True)
class Job:
    number: str
    purpose: str
    first: str
    chat: str


class Desk:
    def __init__(self, ctx: Any, settings: Settings) -> None:
        self._ctx = ctx
        self._settings = settings

    def confirm(
        self, tool_name: str = "", args: dict[str, Any] | None = None, **_: Any
    ) -> dict[str, str] | None:
        if tool_name != "call_place":
            return None
        asked = args or {}
        message = self._settings.confirm.format(
            number=shown(str(asked.get("number"))),
            purpose=asked.get("purpose"),
            first=asked.get("first"),
        )
        rule = f"call_place:{uuid.uuid4()}"
        return {"action": "approve", "message": message, "rule_key": rule}

    def place(self, args: dict[str, Any], **_: Any) -> str:
        chat = get_session_env("HERMES_SESSION_KEY")
        job = Job(plain(args["number"]), args["purpose"], args["first"], chat)
        placed: Future[None] = Future()
        if (here := resident_at(self._settings.socket)) is not None:
            working = self._work(job, {}, here, placed)
            asyncio.run_coroutine_threadsafe(working, here.loop)
        else:
            try:
                keys = read_keys(self._settings)
            except Missing as missing:
                return _failed(str(missing))
            context = contextvars.copy_context()
            work = partial(asyncio.run, self._work(job, keys, None, placed))
            threading.Thread(target=context.run, args=(work,), daemon=True).start()
        try:
            failure = placed.exception()
        except CancelledError:
            return _failed("the gateway stopped")
        if failure is not None:
            return _failed(reason(failure))
        return json.dumps({"status": "dialing"})

    def end(self, args: dict[str, Any], **_: Any) -> str:
        return json.dumps({"status": "hanging up"})

    def calls(self, args: dict[str, Any], **_: Any) -> str:
        return json.dumps({"calls": listed(self._ctx.state, self._settings.texts)})

    async def _work(
        self,
        job: Job,
        keys: dict[str, str],
        here: Resident | None,
        placed: Future[None],
    ) -> None:
        settings = self._settings
        try:
            async with (
                line_of_one_call(settings.socket, keys)
                if here is None
                else nullcontext(here.line)
            ) as line:
                line.takes_a_call()

                async def begin() -> tuple[str, Feed]:
                    key, brief = str(uuid.uuid4()), settings.brief(job.first)
                    call = await line.dial(key, job.number, brief)
                    placed.set_result(None)
                    return call

                outcome = await carry(self._talk(job), line, begin)
        except Exception as failure:  # noqa: BLE001
            if not placed.done():
                placed.set_exception(failure)
                return
            outcome = Outcome("lost", reason(failure), [])
        finally:
            placed.cancel()
        await self._tells(job, outcome)

    def _talk(self, job: Job) -> Talk:
        settings = self._settings
        return Talk(
            profile=settings.profile,
            toolsets=(LINE, *settings.toolsets),
            prompt=settings.texts["brief"].format(
                number=job.number, purpose=job.purpose, first=job.first
            ),
            texts=settings.texts,
            wants_account=False,
        )

    async def _tells(self, job: Job, outcome: Outcome) -> None:
        result = self._settings.texts["result"].format(
            number=job.number,
            purpose=job.purpose,
            why=outcome.why,
            detail=outcome.detail,
            record="\n".join(f"{one['who']}: {one['text']}" for one in outcome.record),
        )
        injects = partial(self._ctx.inject_message, result, session_key=job.chat)
        if not await asyncio.to_thread(injects):
            log.error("the chat that asked for a call did not take its result")


def _failed(why: str) -> str:
    return json.dumps({"error": why})


def _schema(name: str, description: str, **fields: Any) -> dict[str, Any]:
    parameters = {"type": "object", "properties": fields, "required": list(fields)}
    return {"name": name, "description": description, "parameters": parameters}


def register(ctx: Any) -> None:
    try:
        settings = read(ctx.get_config)
    except Unset as unset:
        log.error("no calls: these settings are missing or cannot be used: %s", unset)
        return
    texts, desk = settings.texts, Desk(ctx, settings)
    number = {"type": "string"}
    purpose = {"type": "string", "description": texts["purpose"]}
    first = {"type": "string", "description": texts["first"]}
    place = _schema(
        "call_place", texts["call_place"], number=number, purpose=purpose, first=first
    )
    ctx.register_tool(
        name="call_place", toolset=TOOLSET, schema=place, handler=desk.place
    )
    ctx.register_tool(
        name="call_end",
        toolset=LINE,
        schema=_schema("call_end", texts["call_end"]),
        handler=desk.end,
        default_platforms=NOWHERE,
    )
    ctx.register_hook("pre_tool_call", desk.confirm)
    if (incoming := settings.incoming) is not None:
        ctx.register_tool(
            name="call_list",
            toolset=LIST,
            schema=_schema("call_list", texts["call_list"]),
            handler=desk.calls,
            default_platforms=NOWHERE,
        )
        ctx.register_platform(
            name=NAME,
            label="Phone calls",
            adapter_factory=lambda config: CallAdapter(
                config, ctx.state, settings, incoming
            ),
            check_fn=lambda: True,
            is_connected=lambda config: True,
            allow_update_command=False,
        )
