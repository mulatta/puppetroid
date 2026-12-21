import os
import tempfile
import unittest
from unittest import mock


def isolate_user_config() -> None:
    directory = unittest.enterModuleContext(tempfile.TemporaryDirectory())
    unittest.enterModuleContext(
        mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": directory})
    )
