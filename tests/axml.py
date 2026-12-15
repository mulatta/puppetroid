import struct
import zipfile
from pathlib import Path

ANDROID_NS = "http://schemas.android.com/apk/res/android"
VERSION_CODE = 0x0101021B
VERSION_CODE_MAJOR = 0x01010576
TYPE_STRING, TYPE_INT_DEC, TYPE_INT_HEX = 0x03, 0x10, 0x11


def _pool(strings: list[str], utf8: bool) -> bytes:
    data = b""
    offsets = []
    for s in strings:
        offsets.append(len(data))
        if utf8:
            raw = s.encode()
            data += bytes([len(s), len(raw)]) + raw + b"\0"
        else:
            data += struct.pack("<H", len(s)) + s.encode("utf-16-le") + b"\0\0"
    data += b"\0" * (-len(data) % 4)
    start = 28 + 4 * len(strings)
    header = struct.pack(
        "<HHIIIIII",
        0x0001,
        28,
        start + len(data),
        len(strings),
        0,
        0x100 if utf8 else 0,
        start,
        0,
    )
    return header + struct.pack(f"<{len(strings)}I", *offsets) + data


def axml(
    attrs: list[tuple[str, int | None, int | str]],
    utf8: bool = False,
    hex_ints: bool = False,
) -> bytes:
    mapped = [(name, rid) for name, rid, _ in attrs if rid is not None]
    strings = [name for name, _ in mapped]
    strings += [name for name, rid, _ in attrs if rid is None]
    strings += [ANDROID_NS, "android", "manifest"]
    strings += [v for _, _, v in attrs if isinstance(v, str)]
    resmap_ids = [rid for _, rid in mapped]
    resmap = struct.pack(
        f"<HHI{len(resmap_ids)}I", 0x0180, 8, 8 + 4 * len(resmap_ids), *resmap_ids
    )
    namespace = struct.pack(
        "<HHIIIII",
        0x0100,
        16,
        24,
        1,
        0xFFFFFFFF,
        strings.index("android"),
        strings.index(ANDROID_NS),
    )
    body = b""
    for name, rid, value in attrs:
        ns = strings.index(ANDROID_NS) if rid is not None else 0xFFFFFFFF
        if isinstance(value, str):
            raw, kind, data = strings.index(value), TYPE_STRING, strings.index(value)
        else:
            raw, kind, data = (
                0xFFFFFFFF,
                TYPE_INT_HEX if hex_ints else TYPE_INT_DEC,
                value,
            )
        body += struct.pack("<IIIHBBI", ns, strings.index(name), raw, 8, 0, kind, data)
    ext = struct.pack(
        "<IIHHHHHH", 0xFFFFFFFF, strings.index("manifest"), 20, 20, len(attrs), 0, 0, 0
    )
    element = struct.pack(
        "<HHIII", 0x0102, 16, 16 + len(ext) + len(body), 1, 0xFFFFFFFF
    )
    chunks = _pool(strings, utf8) + resmap + namespace + element + ext + body
    return struct.pack("<HHI", 0x0003, 8, 8 + len(chunks)) + chunks


def write_apk(path: Path, package: str, version_code: int) -> Path:
    manifest = axml([("", VERSION_CODE, version_code), ("package", None, package)])
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("AndroidManifest.xml", manifest)
    return path
