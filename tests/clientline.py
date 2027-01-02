import asyncio
import io
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from unittest import mock

from fakescreen import DUMP
from test_client_screens import page
from test_clients import token
from test_gateway import Opened

sys.path.append(str(Path(__file__).resolve().parents[1] / "src"))

from puppetroid_client import last
from puppetroid_client.cli import main
from puppetroid_client.http import Api
from puppetroid_client.phone import Phone
from puppetroid_client.services import load_services, services_path

OWNERS = re.compile("phone: (reconcile requested|run ended)")
__all__ = ["Line", "page"]


class Terminals:
    def __init__(self) -> None:
        self.here: int | None = None
        self.piped = False

    def leader(self, terminal: int | str) -> int | None:
        return None if self.piped and terminal != "/dev/tty" else self.here


class Line(Opened):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.phone.answers[DUMP] = page("Milk")
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        host, port = self.address
        services = {}
        for name in ("alice", "agent", "idler"):
            path = self.home / name
            path.write_text(token(name))
            path.chmod(0o600)
            url = f"http://{host}:{port}"
            kept = {"file": str(path)}
            services[name] = {"kind": "screen", "url": url, "token": kept}
        self.services = services
        self.enterContext(
            mock.patch.dict(
                os.environ,
                {
                    "XDG_STATE_HOME": str(self.home / "state"),
                    "XDG_CONFIG_HOME": str(self.home),
                },
            )
        )
        self.terminals = Terminals()
        self.enterContext(mock.patch.object(last, "_leader", self.terminals.leader))
        self.enterContext(mock.patch.object(last, "_began", lambda leader: "then"))
        self.enterContext(mock.patch.object(last, "_forget_ended", lambda path: None))
        self.configure("alice")

    def configure(self, *names: str) -> None:
        path = self.home / "puppetroid" / "services.json"
        path.parent.mkdir(exist_ok=True)
        given = {name: self.services[name] for name in names}
        path.write_text(json.dumps({"services": given}))

    def phone_of(self, name: str) -> Phone:
        service = load_services(services_path())[name]
        return Phone(Api(service.address, service.token))

    async def line(
        self, *argv: str, typed: str = "", at: int | None = None, piped: bool = False
    ) -> tuple[int, str, str]:
        self.terminals.here, self.terminals.piped = at, piped
        out, err = (io.TextIOWrapper(io.BytesIO()) for _ in range(2))
        given = io.TextIOWrapper(io.BytesIO(typed.encode()))

        def run() -> int:
            with (
                mock.patch.object(sys, "stdin", given),
                mock.patch.object(sys, "stdout", out),
                mock.patch.object(sys, "stderr", err),
                mock.patch.object(out, "fileno", lambda: 1, create=True),
            ):
                try:
                    return main(list(argv))
                except SystemExit as e:
                    return e.code if isinstance(e.code, int) else 1

        code = await asyncio.to_thread(run)
        said = []
        for stream in (out, err):
            stream.flush()
            stream.seek(0)
            lines = stream.read().splitlines(keepends=True)
            said.append("".join(line for line in lines if not OWNERS.match(line)))
        return code, said[0], said[1]
