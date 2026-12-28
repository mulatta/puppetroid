import types
from typing import Any
from unittest import mock

from fakecompanion import Adapter
from test_call_ops import NUMBER, OwnerSocket, failed

from puppetroid import audit
from puppetroid.socket import MAX_ID

PCM = "sha256:" + "ab" * 32
FILE = "sha256:" + "cd" * 32
CLOSED = {
    "call": "c7",
    "event": "closed",
    "pcm": PCM,
    "file": FILE,
    "state": "closed",
    "dropped": 0,
    "missing": 0,
}


class Recording(OwnerSocket):
    def ops(self) -> list[dict[str, Any]]:
        return [
            {k: v for k, v in record.items() if k not in ("id", "time", "prev", "ms")}
            for record in self.recorded.records("op")
            if record["op"] == "call.recording"
        ]

    async def recorder(self, call: str = "c7") -> Adapter:
        phone = await self.up()
        agent = await self.subscribed()
        phone.call(call, "ringing", NUMBER)
        await agent.event()
        phone.call(call, "ended", NUMBER, cause="remote", ms=9)
        await agent.event()
        return agent

    async def test_the_hashes_of_a_recording_are_a_record_with_its_ref(self):
        agent = await self.recorder()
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
        agent = await self.recorder()
        exported = CLOSED | {"event": "exported"}
        answer = await agent.request("call.recording", ref="recording:57", **exported)
        self.assertEqual(answer, {"ok": True, "result": {}})
        self.assertEqual([op["args"] for op in self.ops()], [exported])

    async def test_a_recording_that_is_cut_is_a_record_that_says_so(self):
        agent = await self.recorder()
        unknown = {k: v for k, v in CLOSED.items() if k != "missing"}
        for args in (
            CLOSED | {"state": "cut", "dropped": 80, "missing": 160},
            unknown | {"state": "cut"},
        ):
            with self.subTest(args=args):
                answer = await agent.request("call.recording", **args)
                self.assertEqual(answer, {"ok": True, "result": {}})
                self.assertEqual(self.ops()[-1]["args"], args)

    async def test_a_recording_that_does_not_say_whether_it_is_whole_is_refused(self):
        agent = await self.adapter()
        for name, value, error in (
            ("state", None, "state is not a str"),
            ("state", "open", "state is not closed or cut"),
            ("dropped", None, "dropped is not a int"),
            ("missing", -1, f"missing is not between 0 and {MAX_ID}"),
        ):
            with self.subTest(name=name, value=value):
                answer = await agent.request("call.recording", **CLOSED | {name: value})
                self.assertEqual(answer, {"ok": False, "error": error})

    async def test_a_record_that_the_audit_file_did_not_take_is_no_receipt(self):
        agent = await self.adapter()
        self.written()
        full = types.SimpleNamespace(f_bavail=0)
        with mock.patch.object(audit.os, "fstatvfs", lambda fd: full):
            answer = await agent.request("call.recording", ref="recording:57", **CLOSED)
        self.assertFalse(answer["ok"], answer)
        self.assertRegex(
            answer["error"], r"^audit unavailable: .*No space left on device"
        )
        self.assertNotIn(b"call.recording", self.written().split(b"MESSAGE=")[0])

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

    async def test_a_value_that_is_no_hash_is_not_written_into_the_audit(self):
        agent = await self.recorder()
        number = "+12025550101"
        for name, value in (("pcm", number), ("file", number), ("pcm", 5)):
            answer = await agent.request("call.recording", **CLOSED | {name: value})
            self.assertFalse(answer["ok"], answer)
        written = self.written()
        self.assertNotIn(number.encode(), written)
        kept = [op["args"] for op in self.ops()]
        self.assertEqual([args["call"] for args in kept], ["c7"] * 3)
        self.assertEqual(kept[0]["file"], FILE)
        hashed = [kept[0]["pcm"], kept[1]["file"], kept[2]["pcm"]]
        for value in hashed:
            self.assertRegex(value, r"^h:[0-9a-f]{32}$")
        self.assertEqual(hashed[0], hashed[1])

    async def test_what_no_call_and_no_event_is_named_is_not_written_into_the_audit(
        self,
    ):
        agent = await self.recorder()
        secret = "+12025550101"
        for op, args, ok in (
            ("call.recording", CLOSED | {"event": secret}, False),
            ("call.recording", CLOSED | {"call": secret}, True),
            ("call.answer", {"call": secret}, True),
            ("call.end", {"call": secret, "held": secret}, False),
            ("call.audio", {"call": secret}, False),
            ("call.dial", {"number": secret, "request": secret}, False),
        ):
            with self.subTest(op=op, args=args):
                answer = await agent.request(op, **args)
                self.assertEqual(answer["ok"], ok, answer)
                kept = self.recorded.records("op")[-1]
                self.assertEqual(kept["op"], op)
                for name, value in args.items():
                    if value == secret:
                        self.assertEqual(
                            kept["args"][name], self.recorded.audit.hash(secret)
                        )
                    else:
                        self.assertEqual(kept["args"][name], value)
        self.assertNotIn(secret.encode(), self.written())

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
