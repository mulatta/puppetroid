import asyncio
import logging
import sys
from types import ModuleType
from typing import Any

from gateway.config import Platform, PlatformConfig
from gateway.platforms._shared import get_scoped_secret
from gateway.platforms.base import BasePlatformAdapter, SendResult

from .chat import Chat, NotSent
from .resident import Resident
from .settings import Incoming, Settings

NAME = "puppetroid-call"
NO_MESSAGES = "a phone call takes no message"

log = logging.getLogger(__name__)

# Hermes imports the plugin once for each profile, and one process has one agent of the voice program.
SHARED = vars(
    sys.modules.setdefault("puppetroid_calls", ModuleType("puppetroid_calls"))
)


class Missing(Exception):
    pass


def resident_at(socket: str) -> Resident | None:
    found = SHARED.get("resident")
    return found if found is not None and found.line.socket == socket else None


def read_keys(settings: Settings) -> dict[str, str]:
    keys = {vendor: get_scoped_secret(name) for vendor, name in settings.keys.items()}
    for vendor, key in keys.items():
        if not key:
            raise Missing(f"the environment has no {settings.keys[vendor]}")
    return keys


class CallAdapter(BasePlatformAdapter):
    def __init__(
        self, config: PlatformConfig, state: Any, settings: Settings, incoming: Incoming
    ) -> None:
        super().__init__(config, Platform(NAME))
        self._state = state
        self._settings = settings
        self._incoming = incoming
        self._staying: asyncio.Task[None] | None = None

    async def connect(self, *, is_reconnect: bool = False) -> bool:
        if SHARED.setdefault("owner", self) is not self:
            return self._fails("another profile has the setting incoming too")
        chat = Chat(self._incoming.platform, self._incoming.chat_id)
        try:
            keys = read_keys(self._settings)
            await chat.takes()
        except (Missing, NotSent) as missing:
            self._leaves()
            return self._fails(str(missing))
        SHARED["resident"] = found = Resident(
            self._state, self._settings, self._incoming, keys, chat
        )
        self._staying = asyncio.create_task(found.run())
        self._staying.add_done_callback(_tells)
        self._mark_connected()
        return True

    async def disconnect(self) -> None:
        self._mark_disconnected()
        if (staying := self._staying) is not None:
            self._staying = None
            staying.cancel()
            await asyncio.gather(staying, return_exceptions=True)
        self._leaves()

    async def send(
        self,
        chat_id: str,
        content: str,
        reply_to: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> SendResult:
        return SendResult(success=False, error=NO_MESSAGES)

    async def get_chat_info(self, chat_id: str) -> dict[str, Any]:
        return {"name": chat_id, "type": "dm"}

    def _leaves(self) -> None:
        if SHARED.get("owner") is self:
            SHARED.pop("resident", None)
            del SHARED["owner"]

    def _fails(self, why: str) -> bool:
        log.error("the plugin answers no calls: %s", why)
        self._set_fatal_error("not_configured", why, retryable=False)
        return False


def _tells(staying: asyncio.Task[None]) -> None:
    if not staying.cancelled() and (failure := staying.exception()) is not None:
        log.error("the plugin answers no calls any more: %s", type(failure).__name__)
