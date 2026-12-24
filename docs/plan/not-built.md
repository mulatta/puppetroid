# Not built yet

These parts are designed above, and no code of them exists:

| Part | Done when |
| --- | --- |
| `device.info` | An adapter reads the battery and the state of the screen without a lease |
| `screen.capture` | See the tasks of [the control plan](screen.md#tasks) |
| [Handoff](handoff.md#handoff), the relay socket, and `puppetroid view` | From another machine, an operator takes a handoff from a test adapter, sees and controls the screen, and returns it. The adapter waits during the handoff and continues after it, and reconcile runs once after the return |
| [Files and shares](#files-and-shares) | A test adapter puts a file of 1 MiB within 10 seconds and shares it to a conversation of the test app, and the app shows the same bytes. A share without a lease and a piece after `last` are refused, and the file is gone after the lease |

[The roadmap](roadmap.md) says what comes next.

## Files and shares

Some apps take a file only through Android's share, and a share to one
conversation needs no tap to pick it. The companion serves the file and sends
the share. Both ops need a lease, because the app comes to the front and may
open the conversation. Neither is built yet.

| Op | Arguments | Result |
| --- | --- | --- |
| `files.put` | `file`: a name that the adapter picks. `data`: base64. `last`: a boolean | `{}`. Each call appends to the file, and `last` closes it. A call carries at most 180000 bytes, and the owner passes it on as one `piece` of [the companion's link](../design/companion.md#the-companion), the same message that carries [the media of a message](../design/messages.md#media-of-a-message) the other way |
| `share.send` | `package`. `shortcut`: a `shortcut_id` from a notification of that package. `files`: a list of `{"file", "mime"}` | `outcome` |

1. The companion keeps each file in its own storage and offers it through its
   own content provider, which gives read access to the receiving app for that
   one share. The receiving app needs no storage permission.
2. Since Android 10 an app without a screen may not start another app's
   screen. The owner starts a screen of the companion with `am start`, and
   that screen sends the share and closes.
3. The share is Android's `ACTION_SEND` with `EXTRA_SHORTCUT_ID`, or
   `ACTION_SEND_MULTIPLE` for several files. It carries nothing that belongs
   to one app.
4. The companion deletes every file when the lease ends.

`done` says that Android started the share. It does not say that the app sent
the file. The app stays in front afterwards, so the adapter reads the screen
to confirm, and leaves it before it closes the lease.

This was checked on one Android 14 phone with a test app and one messenger. The
share opened the conversation at once and posted the picture. A content URI of
the media store that the shell passed, with read access granted by the shell,
failed, because the messenger could not read it.
