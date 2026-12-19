import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock


def credentials(case: unittest.TestCase, files: dict[str, str]) -> Path:
    directory = Path(case.enterContext(tempfile.TemporaryDirectory()))
    for name, value in files.items():
        (directory / name).write_text(value)
    case.enterContext(
        mock.patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": str(directory)})
    )
    return directory
