import ast
import re
import unittest
from pathlib import Path

import puppetroid.adapter

ADAPTER = Path(puppetroid.adapter.__file__).parent
CORE = ADAPTER / "chat"
CHANNEL = CORE / "notification.py"
SMS_CHANNEL = CORE / "sms.py"
CORE_MODULE = "puppetroid.adapter.chat"
APP = ADAPTER / "kakaotalk"
LIBRARY = ADAPTER / "notifications.py"
SMS_LIBRARY = ADAPTER / "sms.py"
NAMES_A_NOTIFICATION = re.compile("notification|session|reply_?target", re.IGNORECASE)
NAMES_SMS = re.compile(r"\bsms\b|puppetroid\.adapter\.sms")


def imported(path):
    found = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            found.append(node.module or "")
            found += [alias.name for alias in node.names]
    return found


def core():
    return sorted(
        path for path in CORE.rglob("*.py") if path not in (CHANNEL, SMS_CHANNEL)
    )


class Layers(unittest.TestCase):
    def test_core_imports_nothing_that_names_a_notification(self):
        self.assertTrue(core())
        for path in core():
            with self.subTest(path=path.name):
                self.assertEqual(
                    [
                        name
                        for name in imported(path)
                        if NAMES_A_NOTIFICATION.search(name)
                    ],
                    [],
                )

    def test_core_imports_nothing_of_sms(self):
        for path in core():
            with self.subTest(path=path.name):
                self.assertEqual(
                    [name for name in imported(path) if NAMES_SMS.search(name)], []
                )

    def test_libraries_import_nothing_from_the_chat_core(self):
        for path in (LIBRARY, SMS_LIBRARY):
            with self.subTest(path=path.name):
                self.assertTrue(imported(path))
                self.assertEqual(
                    [name for name in imported(path) if name.startswith(CORE_MODULE)],
                    [],
                )

    def test_one_channel_imports_nothing_of_the_other(self):
        self.assertEqual(
            [
                name
                for name in imported(SMS_CHANNEL)
                if NAMES_A_NOTIFICATION.search(name)
            ],
            [],
        )
        self.assertEqual(
            [name for name in imported(CHANNEL) if NAMES_SMS.search(name)], []
        )

    def test_nothing_outside_an_app_imports_it(self):
        self.assertTrue(imported(APP / "app.py"))
        for path in sorted(ADAPTER.rglob("*.py")):
            if path.is_relative_to(APP):
                continue
            with self.subTest(path=str(path.relative_to(ADAPTER))):
                self.assertEqual(
                    [name for name in imported(path) if APP.name in name.split(".")],
                    [],
                )


if __name__ == "__main__":
    unittest.main()
