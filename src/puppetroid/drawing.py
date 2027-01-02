from collections.abc import Mapping
from dataclasses import dataclass
from html import escape
from typing import Any

MARK = 'fill="none" stroke="red" stroke-width="4"'
RADIUS = 16
NOTE = 48


@dataclass(frozen=True)
class Mark:
    top: int
    svg: str


def drawing(
    picture: Mapping[str, Any],
    jpeg: str,
    touch: Mapping[str, Any],
    missing: str | None = None,
) -> str:
    width, height, top = picture["width"], picture["height"], picture["top"]
    wide, high = picture["screen"]

    def on_picture(x: int, y: int) -> tuple[int, int]:
        return round(x * width / wide), round((y - top) * height / (high - top))

    args = touch.get("args", {})
    marks: list[Mark] = []
    if at := _place(args.get("at")):
        marks.append(_circle(*at))
    if point := _place(args):
        marks.append(_circle(*on_picture(*point)))
    if (first := _place(args.get("from"))) and (last := _place(args.get("to"))):
        start, end = on_picture(*first), on_picture(*last)
        line = (
            f'<line x1="{start[0]}" y1="{start[1]}" x2="{end[0]}" y2="{end[1]}"'
            f" {MARK}/>"
        )
        marks += [Mark(start[1] - RADIUS, line), _circle(*end)]
    if "touched" in touch:
        left, upper, right, lower = touch["touched"]["bounds"]
        x, y = on_picture(left, upper)
        x2, y2 = on_picture(right, lower)
        box = f'<rect x="{x}" y="{y}" width="{x2 - x}" height="{y2 - y}" {MARK}/>'
        marks.append(Mark(y - RADIUS, box))
    if missing is not None:
        text = (
            f'<text x="8" y="-16" textLength="{width - 16}" fill="red"'
            f' lengthAdjust="spacingAndGlyphs">{escape(missing)}</text>'
        )
        marks.append(Mark(-NOTE, text))
    above = min(min((mark.top for mark in marks), default=0), 0)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg"'
        f' viewBox="0 {above} {width} {height - above}">'
        f'<image width="{width}" height="{height}"'
        f' href="data:image/jpeg;base64,{jpeg}"/>'
        f"{''.join(mark.svg for mark in marks)}</svg>"
    )


def _place(given: object) -> tuple[int, int] | None:
    match given:
        case {"x": int(x), "y": int(y)} if bool not in (type(x), type(y)):
            return x, y
    return None


def _circle(x: int, y: int) -> Mark:
    return Mark(y - RADIUS, f'<circle cx="{x}" cy="{y}" r="{RADIUS}" {MARK}/>')
