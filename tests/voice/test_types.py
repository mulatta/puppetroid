import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import puppetroid_voice

PACKAGE = Path(puppetroid_voice.__file__).parent
CHECK = [
    "ty",
    "check",
    "--output-format=concise",
    "--python-version=3.12",
    f"--extra-search-path={PACKAGE.parent}",
]
SCENE = """\
from typing import Literal, assert_never

from puppetroid_voice.brief import Brief, Custom, Preset, Voice
from puppetroid_voice.session import (
    CallId,
    Closing,
    HoldValue,
    Idle,
    Prepared,
    Reason,
    Running,
    Session,
)
from puppetroid_voice.sound import Sound


class Phone:
    rate: Literal[16000] = 16000


def held(session: Session[Phone]) -> HoldValue | None:
    match session:
        case Running():
            return session.hold
        case Idle() | Prepared() | Closing():
            return None
        case _:
            assert_never(session)


def named(voice: Voice) -> str:
    match voice:
        case Preset():
            return voice.name
        case Custom():
            return voice.id
        case _:
            assert_never(voice)


def scene(
    idle: Idle,
    prepared: Prepared,
    running: Running[Phone],
    closing: Closing,
    session: Session[Phone],
    call: CallId,
    hold: HoldValue,
    audio: Phone,
    brief: Brief,
    slow: Sound[Literal[8000]],
    fast: Sound[Literal[16000]],
) -> None:
"""
LEGAL = [
    "idle.prepare(call, brief).run(hold, audio).close(Reason.ENDED).rest()",
    "prepared.close(Reason.LOST).rest().prepare(call, brief)",
    "running.close(Reason.ASKED)",
    "running.hold, running.audio, running.call, closing.call",
    "fast + fast",
]
ILLEGAL = {
    "an idle session runs": "idle.run(hold, audio)",
    "an idle session closes": "idle.close(Reason.ENDED)",
    "a prepared session is prepared again": "prepared.prepare(call, brief)",
    "a prepared session rests": "prepared.rest()",
    "a running session is prepared": "running.prepare(call, brief)",
    "a running session runs again": "running.run(hold, audio)",
    "a running session rests": "running.rest()",
    "a closing session runs": "closing.run(hold, audio)",
    "a closing session is prepared": "closing.prepare(call, brief)",
    "a closing session closes again": "closing.close(Reason.ENDED)",
    "an idle session has a hold": "idle.hold",
    "a prepared session has a hold": "prepared.hold",
    "a prepared session has the audio": "prepared.audio",
    "a closing session has a hold": "closing.hold",
    "a closing session has the audio": "closing.audio",
    "any session has a hold": "session.hold",
    "a session runs without a hold": "prepared.run(audio)",
    "a session runs without an audio": "prepared.run(hold, None)",
    "a session runs on an audio without a rate": "prepared.run(hold, b'')",
    "a rate stands beside the audio": "prepared.run(hold, audio, 16000)",
    "a session closes without a reason": "running.close()",
    "a hold names a call": "idle.prepare(hold, brief)",
    "a call is a hold": "prepared.run(call, audio)",
    "a text is a call": "idle.prepare('c7', brief)",
    "two rates join": "slow + fast",
}


def checked(*paths: Path) -> tuple[int, dict[str, set[int]]]:
    run = subprocess.run(
        [*CHECK, *map(str, paths)], capture_output=True, text=True, check=False
    )
    errors: dict[str, set[int]] = {}
    for file, line in re.findall(
        r"^(.+?):(\d+):\d+: error\[", run.stdout, re.MULTILINE
    ):
        errors.setdefault(Path(file).name, set()).add(int(line))
    return run.returncode, errors


class Types(unittest.TestCase):
    def test_the_package_passes_the_type_checker(self):
        self.assertEqual(checked(PACKAGE), (0, {}))

    def test_a_fault_in_the_package_would_be_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "site-packages" / "puppetroid_voice"
            copy.mkdir(parents=True)
            for module in PACKAGE.glob("*.py"):
                (copy / module.name).write_text(module.read_text())
            (copy / "fault.py").write_text("fault: int = 'text'\n")
            self.assertEqual(checked(copy), (1, {"fault.py": {1}}))

    def test_only_the_moves_of_a_state_pass_the_type_checker(self):
        last = len(SCENE.splitlines()) + 1
        with tempfile.TemporaryDirectory() as tmp:
            files = {"legal.py": "".join(f"    {line}\n" for line in LEGAL)}
            for at, line in enumerate(ILLEGAL.values()):
                files[f"illegal{at}.py"] = f"    {line}\n"
            for name, body in files.items():
                (Path(tmp) / name).write_text(SCENE + body)
            status, errors = checked(Path(tmp))
            self.assertEqual(status, 1)
            self.assertNotIn("legal.py", errors)
            for at, what in enumerate(ILLEGAL):
                with self.subTest(what=what):
                    self.assertEqual(errors.get(f"illegal{at}.py"), {last})


if __name__ == "__main__":
    unittest.main()
