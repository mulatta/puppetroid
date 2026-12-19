# What the two sides of a link agree on

The owner (Python) and the apps it runs on the phone (Java) are built
separately and talk over a link. The files here write down what each side
sends and expects of the other. Both sides test against them, so a change on
one side fails a test until the other side and the file agree again.

| File | What it lists | Checked by |
| --- | --- | --- |
| `companion.json` | the companion link: the broadcast that wakes the companion, the longest line, and an example of each kind of line each side sends | `tests/test_wire_companion.py` for the owner, `companion/host_check.py` in the flake check `companion` for the companion |

## companion.json

`broadcast` is the `am broadcast` the owner runs: the receiver and the string
extras. The token is a placeholder. The address is the one the owner uses.

`max_line` is the longest line in bytes, without its newline, that either side
reads. A longer line closes the link.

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
