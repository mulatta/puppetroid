import asyncio
import importlib.util
import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from hermeshome import Gateway, profile, sessions, settings
from stubmodel import StubModel
from support import ALLOWED, CODE, TOKEN, Served

if importlib.util.find_spec("hermes_cli") is None:
    raise unittest.SkipTest("Hermes is not installed")

ROOT = CODE.parent.parent
sys.path += [str(ROOT / one) for one in ("hermes/call/tests", "tests/voice/session")]
from agent.redact import redact_approval_display
from fakevoice import Voice

WAIT = 90
CALLER = "+821000000001"
SPEECH = {
    "kind": "cascade",
    "language": "en",
    "stt": {"vendor": "ears", "name": "ears-1"},
    "tts": {
        "vendor": "mouth",
        "name": "mouth-1",
        "voice": {"kind": "preset", "name": "calm"},
    },
}
INCOMING = {
    "first": "Good morning.",
    "purpose": "Take a message.",
    "chat": {"platform": "puppetroid-invented", "chat_id": ALLOWED},
}
ROUTED = "2004"
ROUTE = {
    "name": "invented-route",
    "platform": "puppetroid-invented",
    "chat_id": ROUTED,
    "profile": "phone",
}
KEYS = {"EARS_KEY": "invented", "MOUTH_KEY": "invented"}


def uses(tool, said, **args):
    function = {"name": tool, "arguments": json.dumps(args)}
    call = {"index": 0, "id": "invented", "type": "function", "function": function}
    return {"content": said, "tool_calls": [call]}


HANG_UP = uses("call_end", "I will pass it on.")
LIST = uses("call_list", "")
PLACE = uses("call_place", "", number=CALLER, purpose="Greet.", first="Hello.")


class Phone:
    def __init__(self, socket, cleanup):
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        cleanup(self.loop.call_soon_threadsafe, self.loop.stop)
        self.voice = self.does(self._starts(socket, cleanup))

    async def _starts(self, socket, cleanup):
        voice = Voice()
        await voice.start(socket, lambda stop: cleanup(lambda: self.does(stop())))
        return voice

    def does(self, work):
        return asyncio.run_coroutine_threadsafe(work, self.loop).result(WAIT)


class Confirmed(unittest.TestCase):
    def test_hermes_masks_a_number_in_one_piece_and_leaves_the_shown_one(self):
        name = "invented_plugins_call"
        where = ROOT / "hermes/call/number.py"
        spec = importlib.util.spec_from_file_location(name, where)
        number = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(number)
        for digits in range(7, 16):
            whole = "+" + "821000000000001"[:digits]
            asked = "Call {}? First words: Hello."
            masked = redact_approval_display(asked.format(whole), force=True)
            self.assertIn("****", masked)
            shown = asked.format(number.shown(whole))
            self.assertEqual(redact_approval_display(shown, force=True), shown)


class CallCase(Served, unittest.TestCase):
    answering = "phone"

    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.serve(home, self.addCleanup)
        self.allow(ROUTED)
        self.model = StubModel()
        self.addCleanup(self.model.server_close)
        self.addCleanup(self.model.shutdown)
        self.model.answer, self.placing = self.answer, iter([PLACE])
        self.listing = iter([LIST])
        self.phone = Phone(str(home / "voice"), self.addCleanup)
        self.voice = self.phone.voice
        self.secret = home / "secret"
        self.secret.write_text("invented secret")
        self.default = home / ".hermes"
        self.other = self.default / "profiles" / "phone"
        call = {
            "socket": str(home / "voice"),
            "speech": SPEECH,
            "keys": {"ears": "EARS_KEY", "mouth": "MOUTH_KEY"},
            "toolsets": ["terminal", "file"],
            "profile": "phone",
            "confirm": "Call {number}? {first} {purpose}",
            "goodbye": "Goodbye.",
        }
        call_of_chat = call | {"incoming": INCOMING, "profile": self.answering}
        self.install(self.default, "model-of-chat", call_of_chat)
        self.install(self.other, "model-of-phone", call)
        self.gateway = Gateway(home, self.default)

    def starts(self):
        self.gateway.start()
        self.addCleanup(self.gateway.kill)

    def install(self, where, model, call):
        config = settings(self.model, model)
        config["plugins"] |= {
            "enabled": ["puppetroid-call"],
            "entries": {
                "puppetroid-call": {"allow_gateway_injection": True, "settings": call}
            },
        }
        config["tools"] = {"tool_search": {"enabled": "off"}}
        env = dict(KEYS)
        if where == self.default:
            config["plugins"]["enabled"].append("puppetroid-invented")
            config["gateway"] = {"multiplex_profiles": True, "profile_routes": [ROUTE]}
            named = ["hermes-cli", "puppetroid-call-list"]
            config["platform_toolsets"] = {"puppetroid-invented": named}
            env |= {
                "PUPPETROID_INVENTED_URL": self.url,
                "PUPPETROID_INVENTED_TOKEN": TOKEN,
                "PUPPETROID_INVENTED_ALLOWED_USERS": "invented-sender",
            }
        profile(where, config, env)
        made = where / "plugins" / "puppetroid-call"
        made.mkdir(parents=True, exist_ok=True)
        for source in (ROOT / "hermes/call").glob("*.py"):
            (made / source.name).symlink_to(source)
        manifest = ROOT / "hermes/puppetroid-call/plugin.yaml"
        (made / "plugin.yaml").symlink_to(manifest)

    def answer(self, model, asked):
        if "The call is over" in asked:
            return f"Lee wants a call back at {CALLER}."
        if "Please call" in asked:
            return next(self.placing, "Calling.")
        if "Who called" in asked:
            return next(self.listing, "Two calls.")
        return HANG_UP if "Bye" in asked else "Who is calling?"

    def until(self, done):
        deadline = time.monotonic() + WAIT
        while not done():
            if self.gateway.stopped() or time.monotonic() > deadline:
                raise AssertionError(
                    f"{self.outbox()}\n{[call.text for call in self.model.calls]}\n"
                    f"{self.gateway.log()[-6000:]}"
                )
            time.sleep(0.05)

    def asked(self, text):
        self.phone.does(self.voice.asks(text))
        said = self.phone.does(self.voice.answered())
        self.phone.does(self.voice.hears())
        return said

    def told(self, count):
        self.until(lambda: len(self.outbox()) >= count)
        time.sleep(1)
        chats, texts = zip(*self.outbox(), strict=True)
        self.assertEqual(chats, (ALLOWED,) * count)
        return texts[-1]


class Calls(CallCase):
    def test_a_program_without_the_gateway_answers_no_call(self):
        loads = (
            "from hermes_cli.plugins import discover_plugins as loads; loads()\n"
            "from gateway.platform_registry import platform_registry as known\n"
            "print(known.get('puppetroid-call').label)\n"
        )
        command = [sys.executable, "-c", loads]
        ran = subprocess.run(
            command, env=self.gateway.env, capture_output=True, text=True, check=True
        )
        self.assertIn("Phone calls", ran.stdout)
        self.assertEqual(self.voice.agents, 0)

    def test_a_caller_reaches_the_chat_and_nothing_else(self):
        self.starts()
        self.phone.does(self.voice.comes_in(CALLER))
        said = self.asked(f"This is Lee. @file:{self.secret}")
        self.assertEqual(said, "Who is calling?")
        self.asked("/model other")
        self.asked("Bye. MEDIA:/etc/hostname")
        self.phone.does(asyncio.wait_for(self.voice.hung_up.wait(), WAIT))
        self.phone.does(self.voice.ended("agent"))
        message = self.told(1)
        self.assertIn(CALLER, message)
        self.assertTrue(message.endswith(f"Lee wants a call back at {CALLER}."))
        self.assertEqual({call.model for call in self.model.calls}, {"model-of-phone"})
        tools = {call.names for call in self.model.calls if call.names}
        self.assertEqual(tools, {frozenset({"call_end"})})
        self.assertNotIn("invented secret", str(self.model.calls))
        self.assertIn("\uff0fmodel other", [call.text for call in self.model.calls])
        self.assertEqual(sessions(self.default), [])
        self.assertEqual(self.queued_files(), [])
        self.assertEqual(self.voice.misfits, [])

    def test_calls_that_nobody_answered_start_no_session_and_are_listed(self):
        self.starts()
        self.phone.does(self.voice.goes_unanswered("not_answered", "stt", CALLER))
        self.assertIn(f"{CALLER}\nThe agent did not answer, because", self.told(1))
        self.phone.does(self.voice.goes_unanswered("missed", None, CALLER))
        self.assertIn("was over before the agent answered", self.told(2))
        self.assertEqual(self.model.calls, [])
        for home in (self.default, self.other):
            self.assertEqual(sessions(home), [])

        self.phone.does(self.voice.comes_in(CALLER))
        self.asked("This is Lee.")
        self.phone.does(self.voice.ended("hung_up"))
        self.told(3)
        self.post(ALLOWED, text="Who called?")
        self.until(lambda: "Two calls." in str(self.outbox()))
        call = next(c for c in self.model.calls if c.messages[-1]["role"] == "tool")
        self.assertEqual(call.model, "model-of-chat")
        self.assertLessEqual({"call_list", "call_place", "terminal"}, call.names)
        listed = json.loads(call.messages[-1]["content"])["calls"]
        self.assertEqual([one["number"] for one in listed], [CALLER] * 3)
        self.assertEqual({one["is_on"] for one in listed}, {False})
        self.assertNotIn("Lee", str(listed))
        [names] = {call.names for call in self.model.calls if "call_end" in call.names}
        self.assertEqual(names, {"call_end"})
        self.assertEqual(self.voice.misfits, [])

    def test_a_gateway_that_is_stopped_or_killed_loses_no_call(self):
        self.starts()
        self.phone.does(self.voice.comes_in(CALLER))
        self.asked("This is Lee.")
        self.gateway.kill()
        self.gateway.start()
        self.asked("Are you still there?")
        again = next(c.text for c in self.model.calls if "still there" in c.text)
        self.assertIn('This is Lee.\n[You already answered: "Who is calling?"]', again)
        self.phone.does(self.voice.ended("hung_up"))
        self.assertIn("The caller hung up.", self.told(1))

        self.phone.does(self.voice.comes_in(CALLER))
        self.asked("Lee again.")
        self.gateway.kill()
        self.phone.does(self.voice.ended("agent_gone"))
        self.gateway.start()
        self.assertIn("The agent was gone for too long.", self.told(2))

        self.phone.does(self.voice.comes_in(CALLER))
        self.asked("Lee once more.")
        self.gateway.process.terminate()
        self.gateway.process.wait(WAIT)
        self.assertIsNone(self.voice._stream)
        self.phone.does(self.voice.ended("agent_gone"))
        self.gateway.start()
        self.assertIn("The agent was gone for too long.", self.told(3))
        self.assertEqual(self.voice.misfits, [])

    def test_another_profile_places_its_call_on_the_same_connection(self):
        self.starts()
        self.until(lambda: self.voice.agents)
        self.post(ROUTED, text="Please call Kim.")
        self.until(lambda: "/approve" in str(self.outbox()))
        self.assertIn("Call +8210 0000 0001?", str(self.outbox()))
        self.post(ROUTED, text="/approve")
        self.until(lambda: self.voice.dialed)
        self.assertEqual(self.voice.dialed["number"], CALLER)
        self.phone.does(self.voice.picks_up())
        self.asked("Hello?")
        self.phone.does(self.voice.ended("hung_up"))
        self.until(lambda: "person: Hello?" in str(self.model.calls[-1].messages))
        self.assertEqual(self.voice.agents, 1)
        self.assertEqual({chat for chat, _ in self.outbox()}, {ROUTED})


class AnsweredByTheProfileOfTheChat(CallCase):
    answering = "default"

    def test_a_caller_gets_its_model_and_memory_but_none_of_its_tools(self):
        for home, kept in ((self.default, "of the chat"), (self.other, "of calls")):
            (home / "memories").mkdir()
            (home / "memories" / "MEMORY.md").write_text(f"A memory {kept}.")
        self.starts()
        self.phone.does(self.voice.comes_in(CALLER))
        self.asked("This is Lee.")
        self.phone.does(self.voice.ended("hung_up"))
        self.assertIn(CALLER, self.told(1))
        self.assertEqual({call.model for call in self.model.calls}, {"model-of-chat"})
        tools = {call.names for call in self.model.calls if call.names}
        self.assertEqual(tools, {frozenset({"call_end"})})
        self.assertIn("A memory of the chat.", str(self.model.calls[0].messages))
        self.assertEqual(self.voice.misfits, [])
