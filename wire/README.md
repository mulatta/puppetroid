# What the two sides of a link agree on

The owner (Python) and the apps it runs on the phone (Java) are built
separately and talk over a link. The files here write down what each side
sends and expects of the other. Both sides test against them, so a change on
one side fails a test until the other side and the file agree again.

| File | What it lists | Checked by |
| --- | --- | --- |
| `companion.json` | the companion link: the broadcast that wakes the companion, the longest line, and an example of each kind of line each side sends | `tests/test_wire_companion.py` for the owner, `android/companion/host_check.py` in the flake check `companion` for the companion |
| `uiautomator.json` | the uiautomator link: how the owner starts the server and reaches it, and each JSON-RPC method the owner calls with the kinds of its params and its result | `tests/test_wire_uiautomator.py` for the owner, `android/uiautomator/check_wire.py` in the flake check `uiautomator-wire` for the server |

## companion.json

`broadcast` is the `am broadcast` the owner runs: the receiver and the string
extras. The token and the name in the address are placeholders. The owner
makes both anew for each link, and the address is always `localabstract`.

`max_line` is the longest line in bytes, without its newline, that either side
reads. A longer line closes the link.

`heartbeat` holds two numbers of seconds. The owner sends `ping` every
`period`, and either side closes a link that brought no line for `silence`.

`owner` and `companion` hold example lines, one for each variant of each type
that side sends: a `result` that failed has a `reason` and one that ran has
none, the last `piece` of a stream has `last` and `sha256`. The `version` of
the `hello` example is the link version.

A side passes when the lines it sends have the same shapes as its examples,
no more and no fewer. A shape is the type of the line, the path to an object
inside it, and the names of that object's fields. Lists count each element.
Fields named in `free_form`, such as the extras of a notification, carry any
names and only their own name is checked. Values are not checked.

A side also takes every example the other side sends:

- The owner's test sends the companion's examples to the owner and checks
  that the link stays up and that the owner keeps the file of the ready
  medium.
- The companion's check sends the owner's examples to the companion on the
  emulator and checks that the companion still answers afterwards.

To change a line, change the side that sends it and its example here. The
test of the side that reads it then says whether it still does.

## uiautomator.json

The owner starts `main` with `app_process` and one argument, a name. The
server listens on the socket of that name in the `socket` namespace, prints
`ready` on a line of its own, and answers JSON-RPC 2.0 at `path`.

`methods` lists each method of `service` that the owner calls, the kind of
each param, and the kind of the result the owner reads. A `selector` param is
an object with the fields in `selector`, each set through its setter on that
class.

The owner's test runs the owner's calls against a fake server and compares
the methods, the kinds of their params, and the fields of each selector with
the file, in both directions. The server answers each method with a result of
the listed kind, and the test checks that the owner reads it.

The server's check reads the APK the flake builds with `dexdump`. Each listed
method needs an overload in `service` whose params and result have the listed
kinds, each selector field needs its setter, `main` needs a `main(String...)`
that uses `ready` and `path`, and a class beside it must open the socket.
