import tempfile
import unittest
import zipfile
from pathlib import Path

from axml import VERSION_CODE, VERSION_CODE_MAJOR, axml

from puppetroid.apk import ApkError, read_apk


class ReadApk(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def _apk(self, manifest: bytes) -> Path:
        path = Path(self.dir.name) / "app.apk"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("classes.dex", b"")
            z.writestr("AndroidManifest.xml", manifest)
        return path

    def test_reads_package_and_version_by_resource_id(self):
        apk = self._apk(
            axml([("", VERSION_CODE, 42), ("package", None, "org.example.app")])
        )
        manifest = read_apk(apk)
        self.assertEqual(
            (manifest.package, manifest.version_code), ("org.example.app", 42)
        )

    def test_reads_utf8_pool_and_version_by_name(self):
        apk = self._apk(
            axml(
                [("versionCode", None, 7), ("package", None, "org.example.utf8")],
                utf8=True,
            )
        )
        manifest = read_apk(apk)
        self.assertEqual(
            (manifest.package, manifest.version_code), ("org.example.utf8", 7)
        )

    def test_reads_version_stored_as_hex(self):
        apk = self._apk(
            axml(
                [("", VERSION_CODE, 0x2A), ("package", None, "org.example.app")],
                hex_ints=True,
            )
        )
        self.assertEqual(read_apk(apk).version_code, 42)

    def test_combines_version_code_major(self):
        apk = self._apk(
            axml(
                [
                    ("versionCode", VERSION_CODE, 5),
                    ("versionCodeMajor", VERSION_CODE_MAJOR, 1),
                    ("package", None, "org.example.app"),
                ]
            )
        )
        self.assertEqual(read_apk(apk).version_code, (1 << 32) + 5)

    def test_rejects_manifest_without_version(self):
        apk = self._apk(axml([("package", None, "org.example.app")]))
        with self.assertRaises(ApkError):
            read_apk(apk)

    def test_rejects_file_that_is_not_an_apk(self):
        path = Path(self.dir.name) / "app.apk"
        path.write_bytes(b"not a zip")
        with self.assertRaises(ApkError):
            read_apk(path)

    def test_rejects_missing_file(self):
        with self.assertRaises(ApkError):
            read_apk(Path(self.dir.name) / "missing.apk")


if __name__ == "__main__":
    unittest.main()
