import ast
import re
import unittest
from pathlib import Path

import puppetroid.adapter

ADAPTER = Path(puppetroid.adapter.__file__).parent
CORE = ADAPTER / "chat"
CHANNEL = CORE / "notification.py"
CORE_MODULE = "puppetroid.adapter.chat"
LIBRARY = ADAPTER / "notifications.py"
NAMES_A_NOTIFICATION = re.compile("notification|session|reply_?target", re.IGNORECASE)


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
    return sorted(path for path in CORE.rglob("*.py") if path != CHANNEL)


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

    def test_notifications_library_imports_nothing_from_the_chat_core(self):
        self.assertIn("puppetroid.adapter", imported(LIBRARY))
        self.assertEqual(
            [name for name in imported(LIBRARY) if name.startswith(CORE_MODULE)], []
        )


if __name__ == "__main__":
    unittest.main()
