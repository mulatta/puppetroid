import copy
import dataclasses
import io
import logging
import pickle
import traceback
import unittest
from collections.abc import Iterator
from typing import Any

from puppetroid_voice.brief import (
    Brief,
    Cascade,
    Credential,
    Custom,
    End,
    ForeignVoice,
    Preset,
    Realtime,
    Refused,
    Stt,
    Tool,
    Tts,
    Waits,
    parse,
)

SECRET = "the-secret-of-this-test"
KEYS = {
    "a-vendor": Credential(f"{SECRET}-a"),
    "b-vendor": Credential(f"{SECRET}-b"),
}
ASK = {
    "name": "ask",
    "description": "Asks the agent.",
    "parameters": {"type": "object"},
}
REALTIME: dict[str, Any] = {
    "model": {
        "kind": "realtime",
        "vendor": "a-vendor",
        "name": "a-model",
        "instructions": "Confirm the table for four.",
        "voice": {"kind": "preset", "name": "a-voice"},
        "tools": [ASK],
    },
    "announcement": "This call is recorded.",
    "first": "Good evening.",
    "goodbye": "Good night.",
    "end": {"seconds": 300, "notice_s": 20},
    "patience": {"answer_s": 9, "quiet_s": 60, "gone_s": 2, "first_ms": 1200},
}
CASCADE: dict[str, Any] = REALTIME | {
    "model": {
        "kind": "cascade",
        "language": "ko",
        "stt": {"vendor": "a-vendor", "name": "a-listener"},
        "tts": {
            "vendor": "b-vendor",
            "name": "a-reader",
            "voice": {"kind": "custom", "id": "a-voice-id"},
        },
    },
}
WHOLE = (REALTIME, CASCADE)
WRONG: list[Any] = [None, "", " \t", 0, -1, True, 1.5, [], {}, "text", 7, [7], {"a": 1}]
FIELDS = {
    "model",
    "model.kind",
    "model.vendor",
    "model.name",
    "model.instructions",
    "model.voice",
    "model.voice.kind",
    "model.voice.name",
    "model.tools",
    "model.tools.0",
    "model.tools.0.name",
    "model.tools.0.description",
    "model.tools.0.parameters",
    "announcement",
    "first",
    "goodbye",
    "end",
    "end.seconds",
    "end.notice_s",
    "patience",
    "patience.answer_s",
    "patience.quiet_s",
    "patience.gone_s",
    "patience.first_ms",
}
SILENT = {"announcement", "first", "goodbye", "model.language"}

type Path = tuple[str | int, ...]


def paths(found: Any, path: Path = ()) -> Iterator[Path]:
    members = found.items() if isinstance(found, dict) else enumerate(found)
    for key, value in members:
        yield (*path, key)
        if isinstance(value, dict | list) and key != "parameters":
            yield from paths(value, (*path, key))


def named(path: Path) -> str:
    return ".".join(str(key) for key in path)


def changed(whole: dict[str, Any], path: Path, *value: Any) -> dict[str, Any]:
    data = copy.deepcopy(whole)
    holder: Any = data
    for key in path[:-1]:
        holder = holder[key]
    if value:
        holder[path[-1]] = value[0]
    else:
        del holder[path[-1]]
    return data


def fits(whole: dict[str, Any], path: Path, wrong: Any) -> bool:
    example: Any = whole
    for key in path:
        example = example[key]
    match example:
        case str():
            if named(path) in SILENT and wrong is None:
                return True
            return wrong == "text" and path[-1] not in ("kind", "vendor")
        case int():
            least = 0 if path[-1] == "first_ms" else 1
            return type(wrong) is int and wrong >= least
        case list():
            return wrong == []
        case _:
            return path[-1] in ("parameters", "patience", "end") and isinstance(
                wrong, dict
            )


class Parsed(unittest.TestCase):
    def test_a_brief_names_a_realtime_model(self):
        brief = parse(REALTIME, KEYS)
        self.assertIsInstance(brief, Brief)
        model = brief.model
        assert isinstance(model, Realtime)
        self.assertEqual(
            (model.vendor, model.name, model.instructions),
            ("a-vendor", "a-model", "Confirm the table for four."),
        )
        self.assertEqual(model.key.reveal(), f"{SECRET}-a")
        self.assertEqual(model.voice, Preset("a-vendor", "a-voice"))
        self.assertEqual(brief.first, "Good evening.")
        self.assertEqual(
            model.tools, (Tool("ask", "Asks the agent.", {"type": "object"}),)
        )
        self.assertEqual(brief.end, End(300, 20))
        self.assertEqual(brief.patience, Waits(9, 60, 2, 1200))

    def test_a_brief_names_a_cascade_around_the_agent(self):
        model = parse(CASCADE, KEYS).model
        assert isinstance(model, Cascade)
        self.assertIsInstance(model.stt, Stt)
        self.assertEqual((model.stt.vendor, model.stt.name), ("a-vendor", "a-listener"))
        self.assertEqual(model.stt.key.reveal(), f"{SECRET}-a")
        self.assertEqual((model.tts.vendor, model.tts.name), ("b-vendor", "a-reader"))
        self.assertEqual(model.tts.key.reveal(), f"{SECRET}-b")
        self.assertEqual(model.language, "ko")

    def test_a_sentence_that_nobody_wants_said_is_named_as_none(self):
        for name in ("announcement", "first", "goodbye"):
            with self.subTest(name=name):
                brief = parse(CASCADE | {name: None}, KEYS)
                self.assertIsNone(getattr(brief, name))
                self.assertEqual(getattr(parse(CASCADE, KEYS), name), CASCADE[name])

    def test_a_brief_may_leave_its_patience_to_the_program(self):
        whole = {name: CASCADE[name] for name in CASCADE if name != "patience"}
        self.assertEqual(parse(whole, KEYS).patience, Waits())
        some = parse(CASCADE | {"patience": {"answer_s": 30}}, KEYS)
        self.assertEqual(some.patience, Waits(answer_s=30))

    def test_a_brief_may_leave_its_longest_time_to_the_program(self):
        whole = {name: CASCADE[name] for name in CASCADE if name != "end"}
        for brief in (whole, whole | {"end": {}}):
            with self.subTest(brief=brief):
                self.assertEqual(parse(brief, KEYS).end, End(180, 30))
        some = parse(CASCADE | {"end": {"notice_s": 9}}, KEYS)
        self.assertEqual(some.end, End(180, 9))

    def test_a_voice_belongs_to_the_vendor_that_speaks(self):
        model = parse(CASCADE, KEYS).model
        assert isinstance(model, Cascade)
        self.assertEqual(model.tts.voice, Custom("b-vendor", "a-voice-id"))
        custom = {"kind": "custom", "id": "a-voice-id"}
        model = parse(changed(REALTIME, ("model", "voice"), custom), KEYS).model
        assert isinstance(model, Realtime)
        self.assertEqual(model.voice, Custom("a-vendor", "a-voice-id"))

    def test_a_voice_of_one_vendor_is_not_given_to_another(self):
        key = Credential(SECRET)
        for voice in (Custom("a-vendor", "a-voice-id"), Preset("a-vendor", "a-voice")):
            with self.subTest(voice=voice):
                with self.assertRaises(ForeignVoice):
                    Tts("b-vendor", "a-reader", key, voice)
                with self.assertRaises(ForeignVoice):
                    Realtime("b-vendor", "a-model", key, "Confirm.", voice, ())
                self.assertEqual(Tts("a-vendor", "a-reader", key, voice).voice, voice)

    def offers(self, tools: list[Any]) -> Realtime:
        model = parse(changed(REALTIME, ("model", "tools"), tools), KEYS).model
        assert isinstance(model, Realtime)
        return model

    def test_a_brief_keeps_what_it_read_when_the_input_changes(self):
        parameters: Any = {"type": "object", "properties": {"city": {"type": "string"}}}
        tools = [ASK | {"parameters": parameters}]
        model = self.offers(tools)
        parameters["properties"]["city"]["type"] = "integer"
        parameters["required"] = ["city"]
        self.assertEqual(
            model.tools[0].parameters,
            {"type": "object", "properties": {"city": {"type": "string"}}},
        )

    def test_a_brief_keeps_the_order_of_its_tools(self):
        names = ["look", "ask", "book"]
        model = self.offers([ASK | {"name": name} for name in names])
        self.assertEqual([tool.name for tool in model.tools], names)

    def test_a_brief_ends_after_the_seconds_it_names(self):
        for seconds in (1, 7200):
            with self.subTest(seconds=seconds):
                brief = parse(REALTIME | {"end": {"seconds": seconds}}, KEYS)
                self.assertEqual(brief.end, End(seconds))

    def test_a_brief_may_bring_no_tools(self):
        self.assertEqual(self.offers([]).tools, ())

    def test_a_field_that_the_program_does_not_know_is_left_alone(self):
        self.assertEqual(parse(REALTIME | {"later": 1}, KEYS).end, End(300, 20))


class Refusals(unittest.TestCase):
    def test_the_examples_name_every_field(self):
        self.assertEqual({named(path) for path in paths(REALTIME)}, FIELDS)

    def test_a_brief_without_one_of_its_values_is_refused(self):
        for whole in WHOLE:
            for path in paths(whole):
                if isinstance(path[-1], int) or path[0] in ("patience", "end"):
                    continue
                with self.subTest(path=named(path)):
                    with self.assertRaises(Refused) as no:
                        parse(changed(whole, path), KEYS)
                    self.assertEqual(no.exception.path, named(path))

    def test_a_value_of_the_wrong_kind_is_refused_where_it_stands(self):
        for whole in WHOLE:
            for path in paths(whole):
                for wrong in WRONG:
                    if fits(whole, path, wrong):
                        continue
                    with self.subTest(path=named(path), wrong=wrong):
                        with self.assertRaises(Refused) as no:
                            parse(changed(whole, path, wrong), KEYS)
                        self.assertTrue(no.exception.path.startswith(named(path)))

    def test_what_is_no_object_is_no_brief(self):
        for wrong in WRONG:
            if isinstance(wrong, dict):
                continue
            with self.subTest(wrong=wrong), self.assertRaises(Refused) as no:
                parse(wrong, KEYS)
            self.assertEqual(no.exception.path, "")

    def test_a_count_of_seconds_is_a_whole_number_above_zero(self):
        for wrong in (0, -1, True, 1.5, "300"):
            with self.subTest(wrong=wrong), self.assertRaises(Refused) as no:
                parse(REALTIME | {"end": {"seconds": wrong}}, KEYS)
            self.assertEqual(no.exception.path, "end.seconds")

    def test_two_tools_do_not_share_a_name(self):
        other = ASK | {"name": "look"}
        tools = [ASK, other, ASK | {"description": "Again."}]
        with self.assertRaises(Refused) as no:
            parse(changed(REALTIME, ("model", "tools"), tools), KEYS)
        self.assertEqual(no.exception.path, "model.tools.2.name")

    def test_a_vendor_without_a_key_is_refused_where_it_is_named(self):
        for whole, path in (
            (REALTIME, "model.vendor"),
            (CASCADE, "model.stt.vendor"),
        ):
            with self.subTest(path=path), self.assertRaises(Refused) as no:
                parse(whole, {"b-vendor": KEYS["b-vendor"]})
            self.assertEqual(no.exception.path, path)

    def test_a_refusal_names_the_field_below_the_place_of_the_brief(self):
        with self.assertRaises(Refused) as no:
            parse(changed(CASCADE, ("end", "seconds"), 0), KEYS, "incoming")
        self.assertEqual(no.exception.path, "incoming.end.seconds")
        self.assertIn("incoming.end.seconds", str(no.exception))

    def test_a_voice_is_a_preset_or_a_custom_one(self):
        for voice in ({"kind": "cloned", "id": "a-voice-id"}, "a-voice"):
            with self.subTest(voice=voice), self.assertRaises(Refused) as no:
                parse(changed(REALTIME, ("model", "voice"), voice), KEYS)
            self.assertTrue(no.exception.path.startswith("model.voice"))


def shown(thing: object) -> list[str]:
    lines = io.StringIO()
    log = logging.getLogger("puppetroid_voice.test")
    handler = logging.StreamHandler(lines)
    log.addHandler(handler)
    log.propagate = False
    try:
        log.warning("a brief: %s and %r", thing, thing, extra={"brief": thing})
        log.warning(thing)
    finally:
        log.removeHandler(handler)
    return [
        repr(thing),
        str(thing),
        f"{thing}",
        format(thing),
        lines.getvalue(),
    ]


class Credentials(unittest.TestCase):
    def test_a_credential_gives_its_value_when_asked(self):
        self.assertEqual(Credential(SECRET).reveal(), SECRET)

    def test_a_log_line_shows_what_it_is_given(self):
        self.assertIn(SECRET, shown(SECRET)[-1])
        self.assertIn(SECRET, shown([SECRET])[-1])

    def test_a_credential_never_shows_its_value(self):
        key = Credential(SECRET)
        for thing in (key, [key], {"key": key}, (key,)):
            for text in shown(thing):
                self.assertNotIn(SECRET, text)
        self.assertIn("Credential", repr(key))

    def test_a_brief_never_shows_a_credential(self):
        for whole in WHOLE:
            brief = parse(whole, KEYS)
            things = (brief, brief.model, [brief], dataclasses.asdict(brief))
            for thing in things:
                for text in shown(thing):
                    self.assertNotIn(SECRET, text)
            self.assertIn("a-vendor", repr(brief))

    def test_a_credential_is_not_pickled(self):
        for thing in (Credential(SECRET), *(parse(one, KEYS) for one in WHOLE)):
            for protocol in range(pickle.HIGHEST_PROTOCOL + 1):
                with self.subTest(thing=thing, protocol=protocol):
                    with self.assertRaises(TypeError) as no:
                        pickle.dumps(thing, protocol)
                    self.assertNotIn(SECRET, str(no.exception))

    def test_a_copy_of_a_brief_keeps_its_credential_hidden(self):
        copied = dataclasses.asdict(parse(REALTIME, KEYS))["model"]["key"]
        self.assertIsInstance(copied, Credential)
        self.assertEqual(copied.reveal(), f"{SECRET}-a")
        with self.assertRaises(TypeError):
            pickle.dumps(copied)

    def test_a_refusal_never_shows_a_value(self):
        refused = 0
        for whole in WHOLE:
            for path in paths(whole):
                for wrong in (SECRET, [SECRET], {SECRET: SECRET}):
                    try:
                        parse(changed(whole, path, wrong), KEYS)
                    except Refused as no:
                        refused += 1
                        told = traceback.format_exception(no)
                        for text in (*shown(no), *told, *map(str, no.args)):
                            self.assertNotIn(SECRET, text, named(path))
        self.assertGreater(refused, 2 * len(FIELDS))

    def test_a_brief_that_is_only_a_credential_is_not_repeated(self):
        with self.assertRaises(Refused) as no:
            parse(SECRET, KEYS)
        for text in (*shown(no.exception), *traceback.format_exception(no.exception)):
            self.assertNotIn(SECRET, text)


if __name__ == "__main__":
    unittest.main()
