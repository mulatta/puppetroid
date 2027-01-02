import asyncio
from dataclasses import dataclass
from typing import Any

from gateway.config import Platform, PlatformConfig, load_gateway_config
from gateway.platform_registry import PlatformEntry, platform_registry
from gateway.platforms.base import BasePlatformAdapter


class NotSent(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Chat:
    platform: str
    chat_id: str

    async def takes(self) -> None:
        await asyncio.to_thread(self._finds)

    def pieces(self, text: str) -> list[str]:
        entry, _ = self._finds()
        length = entry.standalone_max_message_length or entry.max_message_length
        if not length or len(text) <= length:
            return [text]
        return BasePlatformAdapter.truncate_message(text, length)

    async def send(self, text: str) -> None:
        entry, config = await asyncio.to_thread(self._finds)
        assert entry.standalone_sender_fn is not None
        told: dict[str, Any] = await entry.standalone_sender_fn(
            config, self.chat_id, text, thread_id=None
        )
        if not told.get("success"):
            raise NotSent(told.get("error") or "the platform gave no reason")

    def _finds(self) -> tuple[PlatformEntry, PlatformConfig]:
        entry = platform_registry.get(self.platform)
        if entry is None:
            raise NotSent(f"this profile has no platform {self.platform}")
        if entry.standalone_sender_fn is None:
            raise NotSent(f"{self.platform} sends nothing without a turn of its chat")
        config = load_gateway_config().platforms.get(Platform(self.platform))
        if config is None or not config.enabled:
            raise NotSent(f"{self.platform} is not set up in this profile")
        return entry, config
