import asyncio
import contextvars
import json
import logging
import threading
import uuid
from concurrent.futures import Future
from typing import Any

from agent.secret_scope import get_secret
from gateway.session_context import get_session_env

from .call import LINE, Job, hold
from .settings import Settings, Unset, read

__all__ = ["register"]

log = logging.getLogger(__name__)

TOOLSET = "puppetroid-call"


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
            number=asked.get("number"),
            purpose=asked.get("purpose"),
            first=asked.get("first"),
        )
        rule = f"call_place:{uuid.uuid4()}"
        return {"action": "approve", "message": message, "rule_key": rule}

    def place(self, args: dict[str, Any], **_: Any) -> str:
        keys = {}
        for vendor, variable in self._settings.keys.items():
            if not (key := get_secret(variable)):
                return _failed(f"the environment has no {variable}")
            keys[vendor] = key
        chat = get_session_env("HERMES_SESSION_KEY")
        job = Job(
            str(uuid.uuid4()), args["number"], args["purpose"], args["first"], chat
        )
        placed: Future[None] = Future()
        context = contextvars.copy_context()
        threading.Thread(
            target=context.run, args=(self._work, job, keys, placed), daemon=True
        ).start()
        if (failure := placed.exception()) is not None:
            return _failed(_why(failure))
        return json.dumps({"status": "dialing"})

    def end(self, args: dict[str, Any], **_: Any) -> str:
        return json.dumps({"status": "hanging up"})

    def _work(self, job: Job, keys: dict[str, str], placed: Future[None]) -> None:
        try:
            ended = asyncio.run(hold(job, self._settings, keys, placed))
        except Exception as failure:  # noqa: BLE001
            if not placed.done():
                placed.set_exception(failure)
                return
            ended = {"why": "lost", "detail": _why(failure), "record": []}
        result = self._settings.texts["result"].format(
            number=job.number,
            purpose=job.purpose,
            why=ended["why"],
            detail=ended["detail"] or "",
            record="\n".join(f"{one['who']}: {one['text']}" for one in ended["record"]),
        )
        if not self._ctx.inject_message(result, session_key=job.chat):
            log.error("the chat that asked for a call did not take its result")


def _why(failure: BaseException) -> str:
    while isinstance(failure, BaseExceptionGroup):
        failure = failure.exceptions[0]
    return str(failure) or type(failure).__name__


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
        default_platforms=("nowhere",),
    )
    ctx.register_hook("pre_tool_call", desk.confirm)
