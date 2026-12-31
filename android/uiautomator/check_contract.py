import json
import re
import sys
from pathlib import Path

KINDS = {
    "Z": "boolean",
    "B": "integer",
    "S": "integer",
    "I": "integer",
    "J": "integer",
    "F": "number",
    "D": "number",
    "V": "null",
    "Ljava/lang/String;": "string",
    "Ljava/util/List;": "array",
    "Lcom/github/uiautomator2/stub/Selector;": "selector",
}
SOCKETS = {
    "localabstract": "Landroid/net/LocalServerSocket;.<init>:(Ljava/lang/String;)V"
}
TYPE = re.compile(r"\[*(?:L[^;]+;|[ZBSIJFDV])")


def kind(descriptor: str) -> str:
    if descriptor.startswith("["):
        return "array"
    return KINDS.get(descriptor, "object")


def signature(descriptor: str) -> tuple[tuple[str, ...], str]:
    params, _, result = descriptor[1:].partition(")")
    return tuple(map(kind, TYPE.findall(params))), kind(result)


def classes(dump: str) -> dict[str, tuple[list[tuple[str, str]], list[str]]]:
    found: dict[str, tuple[list[tuple[str, str]], list[str]]] = {}
    methods: list[tuple[str, str]] = []
    code: list[str] = []
    name = ""
    for line in dump.splitlines():
        if match := re.match(r"\s*Class descriptor\s*: '(L[^']+;)'", line):
            methods, code = found.setdefault(match[1], ([], []))
        elif match := re.match(r"\s*name\s*: '([^']+)'", line):
            name = match[1]
        elif match := re.match(r"\s*type\s*: '(\(.*)'", line):
            methods.append((name, match[1]))
        else:
            code.append(line)
    return found


def internal(java: str) -> str:
    return f"L{java.replace('.', '/')};"


def problems(contract: dict, found: dict) -> list[str]:
    wrong = []
    service = [
        method
        for name in contract["services"]
        for method in found.get(internal(name), ([], []))[0]
    ]
    offered = {(name, signature(type)) for name, type in service}
    for method in contract["methods"]:
        wanted = (method["method"], (tuple(method["params"]), method["result"]))
        if wanted not in offered:
            wrong.append(f"no service has {wanted}")
        returned = {
            type.rpartition(")")[2]
            for name, type in service
            if name == method["method"] and signature(type) == wanted[1]
        }
        getters = {
            (name, signature(type))
            for descriptor in returned
            for name, type in found.get(descriptor, ([], []))[0]
        }
        for field, value in method.get("fields", {}).items():
            getter = (f"get{field[0].upper()}{field[1:]}", ((), value))
            if getter not in getters:
                wrong.append(f"the result of {method['method']} has no {getter}")
    selector, _ = found.get(internal(contract["selector"]["class"]), ([], []))
    setters = {(name, signature(type)) for name, type in selector}
    for field, value in contract["selector"]["fields"].items():
        setter = (f"set{field[0].upper()}{field[1:]}", ((value,), "null"))
        if setter not in setters:
            wrong.append(f"{contract['selector']['class']} has no {setter}")
    methods, code = found.get(internal(contract["main"]), ([], []))
    if ("main", "([Ljava/lang/String;)V") not in methods:
        wrong.append(f"{contract['main']} has no main(String...)")
    for string in (contract["ready"], contract["path"]):
        if not any("const-string" in line and f'"{string}"' in line for line in code):
            wrong.append(f"{contract['main']} does not use {string!r}")
    ours = internal(contract["main"]).rpartition("/")[0]
    opened = SOCKETS[contract["socket"]]
    if not any(
        opened in line
        for descriptor, (_, code) in found.items()
        if descriptor.startswith(ours)
        for line in code
    ):
        wrong.append(f"no class of {ours} opens a {contract['socket']} socket")
    return wrong


def main(contract: str, dump: str) -> None:
    wrong = problems(
        json.loads(Path(contract).read_text()),
        classes(Path(dump).read_text(errors="replace")),
    )
    for line in wrong:
        print(line, file=sys.stderr)
    sys.exit(1 if wrong else 0)


main(*sys.argv[1:])
