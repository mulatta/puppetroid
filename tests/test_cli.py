import contextlib
import io
import json
import unittest
from unittest import mock

from fakephone import FakeApp, FakePhone

from puppetroid import cli
from puppetroid.config import parse_config
from puppetroid.model import Package


class Observe(unittest.TestCase):
    def test_output_is_a_declaration(self):
        phone = FakePhone(
            apps={"org.example.app": FakeApp(3, enabled=False)},
            settings={"global": {"k": "1"}, "secure": {}, "system": {}},
            panel="off",
        )
        out = io.StringIO()
        with (
            mock.patch.object(cli, "connect", return_value=phone),
            contextlib.redirect_stdout(out),
        ):
            self.assertEqual(cli.main(["observe", "--direct", "p"]), cli.NO_DIFF)
        desired = parse_config(
            {"version": 1, "devices": {"p": json.loads(out.getvalue())}}
        ).devices["p"]
        self.assertEqual(desired.apps[Package("org.example.app")].state, "disabled")
        self.assertEqual(desired.settings, {("global", "k"): "1"})
        self.assertEqual(desired.panel, "off")


if __name__ == "__main__":
    unittest.main()
