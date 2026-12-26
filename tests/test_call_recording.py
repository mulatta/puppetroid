from typing import Any

from test_call_ops import OwnerSocket, failed

PCM = "sha256:" + "ab" * 32
FILE = "sha256:" + "cd" * 32
CLOSED = {"call": "c7", "event": "closed", "pcm": PCM, "file": FILE}


class Recording(OwnerSocket):
    def ops(self) -> list[dict[str, Any]]:
        return [
            {k: v for k, v in record.items() if k not in ("id", "time", "prev", "ms")}
            for record in self.recorded.records("op")
            if record["op"] == "call.recording"
        ]

    async def test_the_hashes_of_a_recording_are_a_record_with_its_ref(self):
        agent = await self.adapter()
        answer = await agent.request("call.recording", ref="recording:57", **CLOSED)
        self.assertEqual(answer, {"ok": True, "result": {}})
        self.assertEqual(
            self.ops(),
            [
                {
                    "kind": "op",
                    "peer": "adapter:agent",
                    "device": "phone",
                    "op": "call.recording",
                    "args": CLOSED,
                    "ref": "recording:57",
                    "result": "ok",
                    "claim": "calls",
                }
            ],
        )

    async def test_a_recording_that_was_handed_out_is_a_record_too(self):
        agent = await self.adapter()
        exported = CLOSED | {"event": "exported"}
        answer = await agent.request("call.recording", ref="recording:57", **exported)
        self.assertEqual(answer, {"ok": True, "result": {}})
        self.assertEqual([op["args"] for op in self.ops()], [exported])

    async def test_a_hash_that_is_no_sha256_is_refused(self):
        agent = await self.adapter()
        for name in ("pcm", "file"):
            for value in (
                "ab" * 32,
                "sha256:" + "AB" * 32,
                "sha256:abcd",
                "md5:" + PCM,
            ):
                with self.subTest(name=name, value=value):
                    answer = await agent.request(
                        "call.recording", **CLOSED | {name: value}
                    )
                    self.assertEqual(
                        answer,
                        {
                            "ok": False,
                            "error": f"{name} is not sha256: and 64 hex digits",
                        },
                    )

    async def test_an_event_that_the_owner_does_not_know_is_refused(self):
        agent = await self.adapter()
        answer = await agent.request("call.recording", **CLOSED | {"event": "erased"})
        self.assertEqual(
            answer, {"ok": False, "error": "event is not closed or exported"}
        )

    async def test_the_owner_takes_it_while_the_link_to_the_phone_is_down(self):
        agent = await self.adapter()
        self.assertEqual(
            await agent.call("call.answer", call="c7"), failed("not_connected")
        )
        answer = await agent.request("call.recording", ref="recording:57", **CLOSED)
        self.assertEqual(answer, {"ok": True, "result": {}})
