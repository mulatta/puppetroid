# Files and shares

Some apps take a file only through Android's share, and a share to one
conversation needs no tap to pick it. An adapter puts files on the phone with
`files.put` and shares them with `share.send`. The companion holds the files
and sends the share. Both ops need a lease, because the app comes to the front
and may open the conversation.

[The reference of the owner's ops](../reference/owner.md#filesput) lists both
ops: who may call each, its claim, its arguments, its result and the refusals
of its own.

An adapter does not cut a file itself. `d` of
[`screen`](adapters.md#a-macro) has a function for each op, and both work
in the lease of the block:

```python
async with phone.screen("share", timeout=60) as d:
    with open("receipt.pdf", "rb") as file:
        receipt = await d.put_file("receipt.pdf", "application/pdf", file)
    result = await d.share(shortcut, [receipt])
```

`put_file` reads the file a piece at a time, so no process holds the whole of
it. It returns when the phone holds the file, and raises `Refused`
with the reason when it does not. Each call puts a file of its own, also with
a name that another has, so a call after one that was cut short starts anew.
`share` returns the
[outcome](#outcomes), because an `unknown` one must not be repeated.

## A file

A file belongs to the lease of the connection that put it, and to the
companion link that brought it to the phone. The owner keeps the files on the
lease itself, so another lease has no way to name one. An adapter tells its
files apart by an ID, and the name that the app shows comes with the share. A
name that was also the ID let a second try go to the end of a first one that was
cut short, and the hash fitted what the phone then held.

| State | How the file gets there | What `files.put` does | What `share.send` does |
| --- | --- | --- | --- |
| Arriving | The first piece | Appends the piece | Refuses with `incomplete` |
| Ready | The piece with `last`, when the phone holds the same size and SHA-256 | Refuses with `ended` | Shares it |
| Lost | The link broke, the phone did not answer, or it stored something else | Refuses with `lost` | Refuses with `lost` |
| Gone | The lease ended | Needs a new lease | Needs a new lease |

- A piece goes over [the companion's link](companion.md) as one `piece` line.
  The companion answers the last one with the size and the SHA-256 of what it
  stored. The owner compares both with what the adapter gave it, and keeps no
  copy of the bytes. So a piece before the last can be accepted although the
  phone could not store it, and the last one is then refused with `lost`.
- A lost file stays lost under its ID. If the ID were free again, an
  adapter that goes on after a broken link would start a file in its middle
  and share it. The adapter puts the whole file again under another ID.
- A phone that takes none of a piece for 30 seconds loses the file, so a lease
  does not wait for it without an end.
- The files of one lease together are at most `share.maxBytes` of the device,
  100 MiB unless the host sets another limit. A piece beyond it is refused and
  changes nothing. A file that was not finished counts until the lease or the
  link ends, because the phone still holds it. The owner holds the files that the phone gives in memory and
  these not, so [the media of a message](messages.md#media-of-a-message) has
  limits of its own.
- The companion deletes the files when the lease ends, whatever ends it: the
  owner sends `clear` once the lease's running op is over. It deletes them
  itself when the link closes and when its process starts, so an owner that
  restarts and a companion that dies leave none behind. A share that Android
  runs only after the lease finds no file and starts nothing.

## A share

1. The owner asks the phone's package manager for the one screen of the
   package that takes a share of the files' type, and the phone's shortcut
   service whether the app still has the shortcut. It starts nothing when
   either is missing.
2. Since Android 10 an app without a screen may not start another app's
   screen. So the owner starts the companion's screen `.Share` with `am start`.
   The screen requires `android.permission.DUMP`, which apps cannot get. It
   shows nothing, sends the share and closes.
3. The share is Android's `ACTION_SEND` with `EXTRA_SHORTCUT_ID`, or
   `ACTION_SEND_MULTIPLE` for several files. It carries nothing that belongs
   to one app.
4. The companion offers each file through its own content provider. The
   provider is not exported, and the share gives the receiving app the right to
   read these files alone. Neither app needs a storage permission, and the
   companion asks for no permission that it did not have.

Each file has an address of its own that is never used again, so an app that
keeps an old address cannot read a later file.

### Who may share

The adapter needs the claim `notifications/<package>`, as for a reply, because
a share acts in a conversation of the app. An adapter with
[`grants`](screen.md#the-screen-of-a-macro) shares only to the app of its
lease's grant. A grant with neither `tap` nor `text` is enough. The CLI has
neither op, because it has no notification and so no shortcut to name.

### Outcomes

| `outcome` | Meaning |
| --- | --- |
| `executed` | Android took the share. The app may still ask a person, fail to read the file, or not send it |
| `failed` | Nothing was shared. `reason` says why |
| `unknown` | The companion did not say within 10 seconds whether it sent the share, or the link broke. The caller does not repeat the share, or a person may get the files twice |

| `reason` | What happened |
| --- | --- |
| `no_handler` | The package has no screen that takes this type of share, or several, or it is not installed. With several, Android would show a picker |
| `unknown_shortcut` | The app no longer has the shortcut. Android limits how many an app keeps, so an old conversation can lose its own. What an app does with one that it does not know is its own matter, so the owner does not try |
| `locked` | The keyguard shows. The owner leaves the phone locked |
| `asleep` | The phone sleeps. The owner does not wake it. A phone whose panel alone is off does not sleep |
| `lost` | The phone does not hold a file any more, for example because Android emptied the companion's cache |
| `rejected` | Android refused to start the app's screen. `detail` has the class of the exception |
| `error` | The phone's shell refused to start the companion's screen. `detail` has its text |

`app.start` answers `done` on a phone that sleeps or shows the keyguard,
because Android starts the screen behind it. A share would reach the app there
too, and nobody could see what the app did with it.

## What the caller has to know

- **The caller waits until the app has the file.** The app reads the file when
  it likes, which can be after a confirmation that it asks for. An app that
  opened the file reads it to its end, also after the lease. One that opens it
  after the lease gets a `FileNotFoundException`, and the picture is lost. The
  caller therefore reads the screen until the app shows that it took the file,
  and closes the lease then. The owner does not know when that is.
- **`executed` is not a sent file.** An app may show a confirmation before it
  sends, and the file goes out only after a tap. The adapter handles that
  screen in its lease, and a grant for it lists the button in `tap`.
- **The conversation stays in front.** The app does not close it after the
  share. While a conversation is in front, an app posts no notification for its
  new messages, so an adapter that reads the chat through notifications misses
  them. The caller leaves the conversation, for example with `home`, as soon as
  the app has the file, and does not hold the lease longer than that.
  A device with `idleScreen` goes home at the end of the lease too.
- **The timeout of the lease covers all of it:** the pieces, the share, a
  confirmation, and the app's reading. A lease that times out before the app
  opened the file loses the file.
- **A known popup is not closed first.** The owner closes
  [known popups](screen.md#known-popups) before the ops that write to a node. A
  share brings another screen to the front whatever shows.

## What was checked

The check `share` runs an owner, an adapter with a grant and the test app on the
Android 14 emulator. It covers the bytes that the app shows, several files, each
refusal, a phone that sleeps and one that is locked, an app that opens a file
late, and the end of a lease by a close, a timeout, a killed adapter, a restart
of the owner and one of the companion. The check `companion` covers the same
link without an owner.

On one Android 14 phone, a share to one conversation of a messenger opened the
conversation and posted the picture. That trial ran before these ops existed.
Neither op has run on a real phone. A content URI of the media store that the
shell passed, with read access granted by the shell, failed there, because the
app could not read it. That is why the companion offers the file.

Android 15 and later narrow which app may start a screen, and no check runs
there. API 30 gives a listener no shortcut of a notification, so an adapter has
none to name.
