from collections.abc import Mapping
from typing import Any

MARK = 'fill="none" stroke="red" stroke-width="4"'


def drawing(picture: Mapping[str, Any], jpeg: str, touch: Mapping[str, Any]) -> str:
    width, height, top = picture["width"], picture["height"], picture["top"]
    wide, high = picture["screen"]

    def on_picture(x: int, y: int) -> tuple[int, int]:
        return round(x * width / wide), round((y - top) * height / (high - top))

    args = touch.get("args", {})
    marks = []
    if at := _place(args.get("at")):
        marks.append(_circle(*at))
    if point := _place(args):
        marks.append(_circle(*on_picture(*point)))
    if (first := _place(args.get("from"))) and (last := _place(args.get("to"))):
        start, end = on_picture(*first), on_picture(*last)
        marks.append(
            f'<line x1="{start[0]}" y1="{start[1]}" x2="{end[0]}" y2="{end[1]}"'
            f" {MARK}/>{_circle(*end)}"
        )
    if "touched" in touch:
        left, upper, right, lower = touch["touched"]["bounds"]
        x, y = on_picture(left, upper)
        x2, y2 = on_picture(right, lower)
        marks.append(
            f'<rect x="{x}" y="{y}" width="{x2 - x}" height="{y2 - y}" {MARK}/>'
        )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">'
        f'<image width="{width}" height="{height}"'
        f' href="data:image/jpeg;base64,{jpeg}"/>{"".join(marks)}</svg>'
    )


def _place(given: object) -> tuple[int, int] | None:
    match given:
        case {"x": int(x), "y": int(y)} if bool not in (type(x), type(y)):
            return x, y
    return None


def _circle(x: int, y: int) -> str:
    return f'<circle cx="{x}" cy="{y}" r="16" {MARK}/>'
