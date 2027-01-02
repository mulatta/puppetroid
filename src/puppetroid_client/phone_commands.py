import argparse
from pathlib import Path

from . import screen, script, upkeep
from .command import Command

SCREENS = """\
An answer that shows a screen begins with its name, five letters. Each command that
acts on the phone names the screen that it acts on, and runs only when nothing else
wrote to the phone since. In a terminal it takes the last screen that this terminal
printed. Everywhere else, such as in a pipe or a script, give --screen NAME."""
ELEMENTS = """\
A line of a screen is a node: its role, its text and its number in brackets, which
it keeps in later screens. A line with - went, and one with + is new."""
HOLD = """\
Between two commands the screen is kept for you for a while, and others wait. End it
with puppetroid done."""
TAKEN = """\
Nobody else writes to the phone while it is yours. A screen that you read before is
old. Reading alone does not keep the phone, and puppetroid done does not give it back."""
UNCHANGED = """\
An app that redraws its own window is not noticed."""
FUNCTIONS = """\
The script is Python and runs on this machine. d is the phone. The owner keeps the
text in its audit before the first function runs, and each function sends one op. A
function that fails stops the script, and the exit status is 1. Another party that
writes to the phone in between makes the next write fail with stale. Only the wait
functions, exists(timeout=...) and scroll.to wait for a node, so wait before a tap on
a screen that still loads.

  d.app_start(package_name=None, url=None)
                               start the app's launcher activity, or open a link
  d.press(key)                 press home, back or enter
  d.click(x, y)                tap a point, in pixels
  d.long_click(x, y)           hold a point for 1 second
  d.swipe(fx, fy, tx, ty, duration=0.275)
  d.nodes(all=False)           read the screen: a list of nodes
  d.wait_idle(timeout=10)      wait until the screen comes to rest; false when
                               it did not
  d.info  d.window_size()  d.app_current()
                               read the size of the window and the app in front
  d.last_toast                 read the text of the last toast

  d(text=..., description=..., resourceId=..., className=...,
    packageName=..., instance=...) names a node, and it has:

  .click()  .long_click()      tap the centre of the one node that matches
  .set_text(text)              replace the text of a field
  .wait(timeout=10)            wait until a node matches; false when none did
  .wait_gone(timeout=10)       wait until no node matches
  .exists  .count  .get_text() read the matches once
  .nodes(all=False)            read the nodes under the matches
  .child(text=..., ...)        name a node under this one
  .scroll.to(text=..., ...)    scroll this list until a node under it is in
                               view; true when it is
  .scroll.horiz.to(...)        the same for a list that scrolls sideways;
                               .scroll.vert is the default"""
SHELL = """\
puppetroid shell -- ls /sdcard       runs one command
puppetroid shell < check.sh          runs a script with sh
puppetroid shell -i -- wc -l < list  gives standard input to the command

It ends with the status of the command."""
ADMIN = """\
puppetroid admin kakaotalk chats allow 3
puppetroid admin kakaotalk --help

It ends with the status of the command."""
DIFFERENCE = "It ends with 2 when something differs."


def run_arguments(parser: argparse.ArgumentParser) -> None:
    source = parser.add_mutually_exclusive_group()
    source.add_argument("-c", dest="code", metavar="CODE", help="the script itself")
    source.add_argument(
        "-f", dest="file", metavar="FILE", type=Path, help="a file with the script"
    )


def _acts(name: str, help: str, run, arguments) -> Command:
    return Command(name, help, run, arguments, (SCREENS, UNCHANGED), lines=False)


COMMANDS = (
    Command(
        "read",
        "print the screen: a line for each node that acts or says something",
        screen.read,
        screen.no_arguments,
        (ELEMENTS, SCREENS, HOLD),
        lines=False,
    ),
    _acts(
        "tap", "tap a node, or a point of a picture", screen.tap, screen.tap_arguments
    ),
    _acts(
        "type", "replace the text of a field", screen.type_text, screen.type_arguments
    ),
    _acts("press", "press home, back or enter", screen.press, screen.press_arguments),
    _acts("swipe", "swipe once across a node", screen.swipe, screen.swipe_arguments),
    _acts("open", "open an app or a link", screen.open_app, screen.open_arguments),
    Command(
        "wait",
        "wait for a node or for rest, and end with 1 when it did not come",
        screen.wait,
        screen.wait_arguments,
        lines=False,
    ),
    Command(
        "info",
        "print the app in front and the size of its window",
        screen.info,
        screen.no_arguments,
        lines=False,
    ),
    Command(
        "capture",
        "write a picture of the screen to a file",
        screen.capture,
        screen.capture_arguments,
        ("Tap a point of it with puppetroid tap --at X,Y.",),
        lines=False,
    ),
    Command(
        "done",
        "let others have the screen now",
        screen.done,
        screen.no_arguments,
        lines=False,
    ),
    Command(
        "take",
        "take the phone now and cut off what another party does on it",
        upkeep.take,
        screen.no_arguments,
        (TAKEN,),
        lines=False,
    ),
    Command(
        "give-back",
        "give back the phone that you took",
        upkeep.give_back,
        screen.no_arguments,
        lines=False,
    ),
    Command(
        "run",
        "run a Python script whose functions drive the screen",
        script.run,
        run_arguments,
        (FUNCTIONS,),
        lines=False,
    ),
    Command(
        "shell",
        "run a command or a script in the phone's shell",
        upkeep.shell,
        upkeep.shell_arguments,
        (SHELL,),
        lines=False,
    ),
    Command(
        "observe",
        "print the phone's state as JSON in the shape of a declaration",
        upkeep.observe,
        upkeep.observe_arguments,
        lines=False,
    ),
    Command(
        "plan",
        "print what apply would change",
        upkeep.plan,
        upkeep.plan_arguments,
        (DIFFERENCE,),
        lines=False,
    ),
    Command(
        "apply",
        "reconcile the phone with its declaration and print what is left",
        upkeep.apply,
        upkeep.apply_arguments,
        (DIFFERENCE,),
        lines=False,
    ),
    Command(
        "access",
        "print what each adapter and each client of the phone may do",
        upkeep.access,
        screen.no_arguments,
        lines=False,
    ),
    Command(
        "audit",
        "check the audit's hash chain and find its records",
        upkeep.audit,
        upkeep.audit_arguments,
        lines=False,
    ),
    Command(
        "admin",
        "run a command of a service on the phone's host, such as chats allow",
        upkeep.admin,
        upkeep.admin_arguments,
        (ADMIN,),
        lines=False,
    ),
)
