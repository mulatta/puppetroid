import struct
import zipfile
from dataclasses import dataclass
from pathlib import Path

XML, STRING_POOL, RESOURCE_MAP, START_ELEMENT = 0x0003, 0x0001, 0x0180, 0x0102
UTF8_FLAG = 0x100
TYPE_STRING, TYPE_INT_DEC, TYPE_INT_HEX = 0x03, 0x10, 0x11
ATTRIBUTE_IDS = {0x0101021B: "versionCode", 0x01010576: "versionCodeMajor"}


class ApkError(Exception):
    pass


@dataclass(frozen=True)
class Manifest:
    package: str
    version_code: int


def read_apk(path: Path) -> Manifest:
    try:
        with zipfile.ZipFile(path) as z:
            data = z.read("AndroidManifest.xml")
        return _manifest(data)
    except (
        ApkError,
        OSError,
        zipfile.BadZipFile,
        KeyError,
        IndexError,
        struct.error,
        UnicodeDecodeError,
    ) as e:
        raise ApkError(f"{path}: {e}") from e


def _manifest(data: bytes) -> Manifest:
    kind, header_size, _ = struct.unpack_from("<HHI", data)
    if kind != XML:
        raise ApkError("AndroidManifest.xml is not binary XML")
    strings: list[str] = []
    resource_ids: tuple[int, ...] = ()
    pos = header_size
    while pos < len(data):
        kind, header_size, size = struct.unpack_from("<HHI", data, pos)
        if size < header_size or header_size < 8:
            raise ApkError(f"bad chunk at {pos}")
        if kind == STRING_POOL:
            strings = _strings(data, pos)
        elif kind == RESOURCE_MAP:
            count = (size - header_size) // 4
            resource_ids = struct.unpack_from(f"<{count}I", data, pos + header_size)
        elif kind == START_ELEMENT:
            attrs = _attributes(data, pos + header_size, strings, resource_ids)
            return _from_attributes(attrs)
        pos += size
    raise ApkError("no manifest element")


def _attributes(
    data: bytes, pos: int, strings: list[str], resource_ids: tuple[int, ...]
) -> dict[str, int | str]:
    _, name, start, size, count = struct.unpack_from("<IIHHH", data, pos)
    if strings[name] != "manifest":
        raise ApkError(f"first element is {strings[name]!r}, not 'manifest'")
    attrs: dict[str, int | str] = {}
    for i in range(count):
        _, name, _, _, _, kind, value = struct.unpack_from(
            "<IIIHBBI", data, pos + start + i * size
        )
        key = (
            ATTRIBUTE_IDS.get(resource_ids[name], "")
            if name < len(resource_ids)
            else strings[name]
        )
        if kind == TYPE_STRING:
            attrs[key] = strings[value]
        elif kind in (TYPE_INT_DEC, TYPE_INT_HEX):
            attrs[key] = value
    return attrs


def _from_attributes(attrs: dict[str, int | str]) -> Manifest:
    package = attrs.get("package")
    version = attrs.get("versionCode")
    major = attrs.get("versionCodeMajor", 0)
    if not isinstance(package, str):
        raise ApkError("manifest has no package")
    if not isinstance(version, int) or not isinstance(major, int):
        raise ApkError("manifest has no integer versionCode")
    return Manifest(package, (major << 32) | version)


def _strings(data: bytes, pos: int) -> list[str]:
    _, header_size, _, count, _, flags, start = struct.unpack_from(
        "<HHIIIII", data, pos
    )
    offsets = struct.unpack_from(f"<{count}I", data, pos + header_size)
    decode = _utf8 if flags & UTF8_FLAG else _utf16
    return [decode(data, pos + start + offset) for offset in offsets]


def _utf8(data: bytes, pos: int) -> str:
    _, pos = _length8(data, pos)
    size, pos = _length8(data, pos)
    return data[pos : pos + size].decode()


def _length8(data: bytes, pos: int) -> tuple[int, int]:
    if data[pos] & 0x80:
        return (data[pos] & 0x7F) << 8 | data[pos + 1], pos + 2
    return data[pos], pos + 1


def _utf16(data: bytes, pos: int) -> str:
    (size,) = struct.unpack_from("<H", data, pos)
    pos += 2
    if size & 0x8000:
        (low,) = struct.unpack_from("<H", data, pos)
        size = (size & 0x7FFF) << 16 | low
        pos += 2
    return data[pos : pos + 2 * size].decode("utf-16-le")
