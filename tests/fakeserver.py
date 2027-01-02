import threading
import time
from typing import Any

from fakescreen import DUMP, EXIST, INFOS, Screen

from puppetroid.adb import PhoneGone
from puppetroid.cut import ACTION, until_cut
from puppetroid.model import Finding, Reason
from puppetroid.phone import Done, Outcome
from puppetroid.reconcile import CommandFailed
from puppetroid.uiautomator import MethodFailed, Uiautomator, Unanswered


class FakeServer(Uiautomator):
    def __init__(self, name: str):
        super().__init__(name)
        self.log: list[str] = []
        self.plugged = True
        self.fails: set[str] = set()
        self.answers_error: set[str] = set()
        self.errors: dict[str, str] = {}
        self.answers: dict[str, Any] = {}
        self.calls: list[tuple[str, list[Any]]] = []
        self.launches: Outcome = Done()
        self.breaks: set[str] = set()
        self.held: str | None = None
        self.released = threading.Event()
        self.booted = threading.Event()
        self.booted.set()

    def hold(self, step: str) -> None:
        self.held = step
        self.released.clear()

    def release(self) -> None:
        self.held = None
        self.released.set()

    def write(self, step: str) -> None:
        if not self.plugged:
            raise PhoneGone(self.name, Finding("", Reason.DEVICE_GONE))
        self.log.append(step)
        if self.held == step:
            cut, ends = threading.Event(), time.monotonic() + 5
            with until_cut(cut.set):
                while not (self.released.wait(0.005) or cut.is_set()):
                    if time.monotonic() > ends:
                        break
            self.log.append(f"{step} ended")

    def _step(self, step: str) -> None:
        if step in self.fails:
            raise CommandFailed(f"{step} failed")
        self.write(step)

    def start(self) -> None:
        self._step("start")

    def call(self, method: str, params: list[Any], timeout: float) -> Any:
        self.write(method)
        self.calls.append((method, params))
        action = ACTION.get()
        if action is not None and action.cut:
            raise Unanswered(f"{method} was cut off")
        if method in self.breaks:
            raise RuntimeError(method)
        if method in self.fails:
            raise Unanswered(f"{method} timed out")
        if method in self.answers_error:
            raise MethodFailed("not found")
        if method in self.errors:
            raise MethodFailed(self.errors[method])
        if method in (INFOS, EXIST) and method not in self.answers:
            return Screen(self.answers[DUMP]).call(method, params, timeout)
        return self.answers.get(method, params)

    def stop(self) -> None:
        self._step("stop")

    def launch(self, package: str) -> Outcome:
        self.write("am start")
        self.calls.append(("am start", [package]))
        return self.launches

    def view(self, url: str, package: str | None) -> Outcome:
        self.write("am start")
        self.calls.append(("am start", [url, package]))
        return self.launches

    def boot(self) -> None:
        self.booted.wait(5)

    def restore(self) -> None:
        self._step("home")
