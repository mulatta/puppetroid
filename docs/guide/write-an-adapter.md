# Write an adapter with a macro

You start with an empty directory and end with an adapter that saves a note in
an app, and with a test that runs it. You need no phone and no running owner.
This page is enough for that. The links lead to the full rules. The owner is the
process that holds the phones of a host and decides what an adapter may do.

The app is `com.example.notes`, which does not exist. Its screen has a text
field with the resource ID `note` and a button with the resource ID `save`.
After a tap on the button, the app shows the notes in a list with the ID
`list`.

The directory has three files at the end:

| File | What it holds |
| --- | --- |
| `puppetroid.toml` | What the adapter may do |
| `notes.py` | The macro, a function that drives the screen |
| `test_notes.py` | The test, which runs the macro against a fake owner |

## 1. Get the library

The library is the Python package `puppetroid-adapter`. It needs Python 3.12 or
newer and no other package. The package does not contain Python itself.

With Nix and the network, open a shell that has both:

```sh
nix shell --impure --expr 'let
  flake = builtins.getFlake "github:mulatta/puppetroid";
  system = builtins.currentSystem;
  pkgs = flake.inputs.nixpkgs.legacyPackages.${system};
in pkgs.python3.withPackages (_: [ flake.packages.${system}.puppetroid-adapter ])'
```

If you have the built package as a directory instead, put its `site-packages` on
the path of the `python3` that you have. Write the real directory in place of
`/nix/store/…-puppetroid-adapter-0.1.0`, and repeat the line in each new shell:

```sh
export PYTHONPATH=$(echo /nix/store/…-puppetroid-adapter-0.1.0/lib/python3*/site-packages)
```

Check it. The command prints `ok`:

```sh
python3 -c 'import puppetroid.adapter.testing; print("ok")'
```

## 2. State the rights

Write `puppetroid.toml`:

```toml
app = "com.example.notes"

[macro.add]
tap = ["save"]
text = ["note"]
```

`app` is the package of the app. Each table `macro.<name>` is one macro. `tap`
lists the resource IDs that the macro may tap, and `text` lists the ones that it
may fill. A macro that does neither has an empty table. Write an ID without the
`com.example.notes:id/` in front. A macro may always start its app, read it,
scroll it, and press home and back.

## 3. Write the macro

Write `notes.py`:

```python
import asyncio
import sys

from puppetroid.adapter import Connection, connect

APP = "com.example.notes"


async def add(phone: Connection, text: str) -> list[str]:
    async with phone.screen("add") as d:
        await d.app_start(APP)
        if not await d(resourceId="note").wait(timeout=10):
            raise RuntimeError("the app shows no field for a note")
        await d(resourceId="note").set_text(text)
        await d(resourceId="save").click()
        if not await d(resourceId="list").wait(timeout=10):
            raise RuntimeError("the app shows no list after the tap")
        return [node["text"] for node in await d(resourceId="list").nodes()]


async def main() -> None:
    phone = await connect("notes")
    try:
        await phone.call("device.wait_ready")
        print(await add(phone, sys.argv[1]))
    finally:
        await phone.close()


if __name__ == "__main__":
    asyncio.run(main())
```

- `connect("notes")` connects to the owner of this host as the adapter `notes`,
  the name that the host registers.
- `device.wait_ready` returns when the phone is connected and is in the state
  that the adapter needs. It needs no right.
- `phone.screen("add")` takes the phone for the macro `macro.add` of the file
  and gives it back at the end of the block, also after an error. No other
  adapter works on the screen in between. An SMS or a reply to a notification
  that another adapter sends still leaves. The block may last 60 seconds
  unless the host sets another limit. After that each function raises
  `Refused`.
- `d(resourceId="note")` names a node by its short ID and sends nothing. It also
  takes `text`, `description`, `className`, `packageName` and `instance`.

These functions of `d` send a request, and each one needs `await`:

| Function | What it does |
| --- | --- |
| `d.app_start(APP)` | Starts the app |
| `d(…).wait(timeout=10)` | Waits up to 10 seconds for the node. True when it came, and false when it did not |
| `d(…).wait_gone(timeout=10)` | The same, until no such node is left |
| `d(…).exists`, `d(…).count` | Whether the node is there now, and how many match |
| `d(…).click()` | Taps the node |
| `d(…).set_text("milk")` | Replaces the text of a field |
| `d(…).get_text()` | The text of the node itself |
| `d(…).nodes()` | The nodes under the node, at any depth, without the node itself. Each one is a dictionary with `text`, `desc` and `res_id` |
| `d.nodes()` | The same for every node of the app. Both leave out a node without a text, a description and an ID, unless you pass `all=True` |
| `d(…).scroll.to(text="milk")` | Scrolls the list until a node with that text is in view. True when it is |
| `d.press("back")`, `d.press("home")` | Presses a key |

In a dictionary of `nodes()`, `res_id` is the whole ID, such as
`com.example.notes:id/list`. Only `wait`, `wait_gone`, `scroll.to`,
`exists(timeout=…)` and `d.wait_idle` wait. Wait for a node before you use it,
because an app needs time after each act.
[Run](../design/cli.md#run) has the full list. It shows the functions without `await`,
because a script of `puppetroid run` needs none.

## 4. Write the test

Write `test_notes.py`:

```python
import unittest
from pathlib import Path

from notes import APP, add
from puppetroid.adapter import connect
from puppetroid.adapter.testing import FakeOwner, Screen, View

RIGHTS = Path(__file__).with_name("puppetroid.toml")
EDITOR = Screen(APP, View("note"), View("save", "Save"))
SAVED = Screen(APP, View("list", children=[View(text="milk")]))


class Add(unittest.IsolatedAsyncioTestCase):
    async def test_it_saves_a_note_and_reads_the_list(self):
        owner = await self.enterAsyncContext(
            FakeOwner(
                "notes",
                RIGHTS,
                after={("app.start", APP): EDITOR, ("input.tap", "save"): SAVED},
            )
        )
        phone = await connect("notes", owner.path)
        self.addAsyncCleanup(phone.close)

        self.assertEqual(await add(phone, "milk"), ["milk"])
        self.assertEqual(
            owner.done,
            [
                ("app.start", APP),
                ("input.text", "note", "milk"),
                ("input.tap", "save"),
            ],
        )


if __name__ == "__main__":
    unittest.main()
```

`FakeOwner` listens on a socket, as the owner on the host does, and
`connect("notes", owner.path)` connects to that socket in place of the host's.
It reads your `puppetroid.toml` and decides on each request with the owner's own
code. The test calls `add` and not `main`.
`after` says which screen the phone shows after an act, and `owner.done` lists the
acts that reached the phone. [The fake owner](#the-fake-owner) lists how an act
is written.

Run it in the directory:

```sh
python3 -m unittest
```

The last line is `OK`.

## 5. See a refusal

Change `tap = ["save"]` in `puppetroid.toml` to `tap = []` and run the test
again. It fails with the error that the owner on a host gives:

```text
puppetroid.adapter.Refused: adapter 'notes' has no grant for input.tap
```

Put `save` back. You now have an adapter with one macro and one test.

## The fake owner

`FakeOwner(adapter, rights, path=None, *, shown=None, after=None, delay=0)` takes
the adapter's name, the path of its `puppetroid.toml`, and the socket to listen
on. Without a path it makes a socket of its own, and `owner.path` names it.

| Name | What it is |
| --- | --- |
| `shown`, `show(screen)` | The screen that the phone shows now. Without `shown`, the phone starts on its launcher |
| `after` | A dictionary from an act to the screen that follows it. An act that it does not name leaves the screen as it is, except that `app.start` brings the app to the front, `home` shows the launcher, and `input.text` puts its text into the field |
| `delay` | The seconds between an act and its screen in `after`. The phone shows the old screen until then. A test with `delay=0.2` fails when the macro forgets to wait |
| `done` | The acts that reached the phone, in order |
| `toast` | The text of the last toast, or `None` |
| `files` | The bytes of each file that `put_file` has on the phone now |
| `shares` | The shares that reached the owner, each with its `package`, `shortcut`, `ref` and `files`. A file has its `name`, `mime` and `data` |
| `share_answers` | The results of the next shares, such as `{"outcome": "failed", "reason": "locked"}`. `None` answers nothing. Without an entry, a share is `executed` |
| `app_fetches` | An `asyncio.Event`. While it is set, as it is at first, the app reads each shared file whole, and `fetched` of the connection is true. A test that clears it has an app that opens no file |
| `on_put` | A function that the fake calls with each piece of a file and whether it is the last |
| `using()` | A block in which another party uses the screen, as in `async with owner.using():`. A lease with `unless_in_use` is refused with the reason `screen_in_use` meanwhile, and one without it waits |
| `refuse` | A dictionary from an op to the error that the owner answers it with, such as `{"input.tap": "the lease timed out"}` |

`done` and `after` write an act as a tuple. A node is named by its short
resource ID, or else by its text, its description or its class:

| Function of `d` | The act |
| --- | --- |
| `app_start(APP)` | `("app.start", APP)` |
| `d(…).click()` | `("input.tap", "save")` |
| `d(…).set_text("milk")` | `("input.text", "note", "milk")` |
| `press("back")` | `("input.key", "back")` |
| `share("friend-7", [file])` | `("share.send", APP)`, unless the result is `failed` |
| `d(…).scroll.to(…)` | `("screen.scroll", "list", "vertical")` |

`Screen(app, *views)` is what the app in front shows. `View(res_id, text)` is one
node. It also takes `desc`, `class_name`, `bounds`, `clickable`,
`long_clickable`, `enabled`, `checkable`, `checked`, `selected`, `children`, and
`package` for a node of another app.

This class for `test_notes.py` has a test for another app that comes to the front,
and one that expects a refusal. The second one needs an empty table
`[macro.look]` in `puppetroid.toml`:

```python
from puppetroid.adapter import Refused


class Refusals(unittest.IsolatedAsyncioTestCase):
    async def test_it_types_nothing_into_another_app(self):
        other = Screen("com.example.other", View("note"))
        owner = await self.enterAsyncContext(
            FakeOwner("notes", RIGHTS, after={("app.start", APP): other}, delay=0.2)
        )
        phone = await connect("notes", owner.path)
        self.addAsyncCleanup(phone.close)
        async with phone.screen("add") as d:
            await d.app_start(APP)
            self.assertFalse(await d(resourceId="note").wait(timeout=1))

    async def test_look_may_not_tap(self):
        owner = await self.enterAsyncContext(FakeOwner("notes", RIGHTS, shown=EDITOR))
        phone = await connect("notes", owner.path)
        self.addAsyncCleanup(phone.close)
        with self.assertRaisesRegex(Refused, "no grant for input.tap"):
            async with phone.screen("look") as d:
                await d(resourceId="save").click()
        self.assertEqual(owner.done, [])
```

`Refused` says that the adapter may not do something. `Failed` of
`puppetroid.adapter.screen` says that the phone could not do it, and its `reason`
says why. A test can go wrong in these ways:

| What you see | Why |
| --- | --- |
| `Refused: adapter '…' has no grant for …` | `puppetroid.toml` does not list the ID, or the op is one that a macro never has, such as a tap at a point, a long tap or `enter` |
| `Refused: adapter '…' has no grant '…'` | `puppetroid.toml` has no table `macro.<name>` |
| `Failed: … failed: no_match` | The screen has no such node at that moment. `get_text` gives it as `screen.wait failed` |
| `Failed: … failed: ambiguous` | Several nodes match. Name one with more keys, or with `instance` |
| `Failed: … failed: outside_grant` | `press("back")`, `scroll`, `d.info` or `d.last_toast` while another app is in front |
| `Failed: … failed: disabled` | The node is not enabled |
| `wait` takes its whole timeout and gives false | The node never came, or another app is in front. A macro sees no node of another app. Check `after` |

A wait for a node that never comes takes its real time. For a test of that case,
give the macro its timeout as an argument and pass a short one, such as 1.

The fake owner also serves the ops for notifications and SMS to an adapter with
those claims. It does not serve the call ops, and it knows no adapter that has
the whole screen. It says nothing about the real app: whether an ID exists,
which screen follows a tap, and how long a screen takes are what you told it.

## Run it on a host

Find the IDs of the real app first. Open the app on the phone and read its screen, with
[a token](host-and-phone.md#a-person-with-a-token) that may use the app. The ID for the file is the part after `:id/`:

```sh
puppetroid run -c 'for node in d.nodes(): print(node["res_id"], node["text"])'
```

Then register the adapter in the NixOS configuration of the host. The name is
the one that `connect` uses, and the program runs as the user
`puppetroid-notes`. puppetroid starts a program only for the chat and call
options, so define a service of your own for `notes.py`, with `User =
"puppetroid-notes"`, and `after` and `requires` on `puppetroid.service`. On a
host with an audio link, give it the sandbox of
[`sandbox.nix`](../../nix/modules/sandbox.nix) too, so that it cannot open a
Bluetooth socket:

```nix
puppetroid.adapters.notes = {
  device = "phone1";
  rights = ./puppetroid.toml;
};
users.users.puppetroid-notes = {
  isSystemUser = true;
  group = "puppetroid-notes";
};
users.groups.puppetroid-notes = { };
```

Before you deploy, compare the rights that the adapters have with the ones that
they would get. Write the name of your host in place of `phone-host`:

```sh
nix build -o new-config.json \
  '.#nixosConfigurations.phone-host.config.environment.etc."puppetroid/config.json".source'
diff <(puppetroid-owner access) <(puppetroid-owner access --config new-config.json)
```

[The options reference](../reference/options.md) lists the other options, and
[Adapters](../design/adapters.md#adapters) says what else an adapter owes the owner. An
adapter that serves the chats of an app starts from [the chat core](../design/chat.md).
