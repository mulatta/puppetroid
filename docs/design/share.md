# Files and shares

Some apps take a file only through Android's share, and a share to one
conversation needs no tap to pick it. An adapter puts files on the phone with
`files.put` and shares them with `share.send`. The companion holds the files
and sends the share. The share needs a lease, because the app comes to the front
and may open the conversation. A file needs none. It goes to the phone while
another party has the screen, and a large one keeps nobody from it. An adapter that
wants an answer at once in place of a wait asks for the lease with
[`unless_in_use`](screen.md#a-lease-that-does-not-wait), as
[the chat service does](chat.md#a-file-that-finds-the-screen-in-use).

`files.fetched` says [when the app has a file](#when-the-app-has-the-file).

[The reference of the owner's ops](../reference/owner.md#filesput) lists the
three ops: who may call each, its claim, its arguments, its result and the
refusals of its own.

An adapter does not cut a file itself. `put_file` of its connection does, and
[`screen`](adapters.md#a-macro) then has the lease for the share alone:

```python
with open("receipt.pdf", "rb") as file:
    async with phone.put_file("receipt.pdf", "application/pdf", file) as receipt:
        async with phone.screen("share") as d:
            result = await d.share(shortcut, [receipt])
```

`put_file` reads the file a piece at a time, so no process holds the whole of
it. Its block begins when the phone holds the file, and the phone deletes the file
when the block ends. It raises `Refused` with the reason when the file did not
arrive. Nothing went to a person then, so the adapter may put it again. Each
block puts a file of its own, also with a name that another has. `share`
returns the [outcome](#outcomes), because an `unknown` one must not be repeated.

## A file

A file belongs to the connection that put it, and to the companion link that
brought it to the phone. Each connection of the same adapter may share it, because
a lease has a connection of its own, and no other adapter can name it. An adapter
tells its files apart by an ID, and the name that the app shows comes with the share. A
name that was also the ID let a second try go to the end of a first one that was
cut short, and the hash fitted what the phone then held.

| State | How the file gets there | What `files.put` does | What `share.send` and `files.fetched` do |
| --- | --- | --- | --- |
| Arriving | The first piece | Appends the piece | Refuse with `incomplete` |
| Ready | The piece with `last`, when the phone holds the same size and SHA-256 | Refuses with `ended` | Share it, and answer for it |
| Lost | The link broke, the phone did not answer, it stored something else, or a reload took the adapter from the device | Refuses with `lost` | Refuse with `lost` |
| Gone | The connection closed | Starts a new file | Refuse with `unknown_file` |

- A piece goes over [the companion's link](companion.md) as one `piece` line.
  The companion answers the last one with the size and the SHA-256 of what it
  stored. The owner compares both with what the adapter gave it, and keeps no
  copy of the bytes. So a piece before the last can be accepted although the
  phone could not store it, and the last one is then refused with `lost`.
- A lost file stays lost under its ID. If the ID were free again, an
  adapter that goes on after a broken link or a reload would start a file in its
  middle and share it. The adapter puts the whole file again under another ID.
- An ID stands for one file of the adapter. A piece for a file that another
  connection put is refused with `taken`.
- A phone that takes none of a piece for 30 seconds loses the file, so an adapter
  does not wait for it without an end.
- The files of all connections of one adapter together are at most `share.maxBytes` of the device,
  100 MiB unless the host sets another limit. A piece beyond it is refused and
  changes nothing. A file that was not finished counts until its connection or
  the link closes, because the phone still holds it. The owner holds the files that
  the phone gives in memory and these not, so
  [the media of a message](messages.md#media-of-a-message) has limits of its own.
- The companion deletes the files of a connection when it closes, whatever closes
  it: the owner sends `clear` with their streams. It deletes all files itself when
  the link closes and when its process starts, so an owner that restarts and a
  companion that dies leave none behind. The end of a lease deletes none. A share
  that Android runs only after the file is gone starts nothing.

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
lease's grant. A grant with neither `tap` nor `text` is enough. Such an adapter puts
a file without a lease too, because the file reaches no app before a share. The CLI has
neither op, because it has no notification and so no shortcut to name.

### When the app has the file

`executed` says that Android took the share, and nothing of the file.
`files.fetched` waits until the app has read every byte of the file, for at most
its `timeout`. `fetched` of the connection calls it, inside the block of `put_file`:

```python
taken = await phone.fetched(receipt, timeout=30)
```

The companion answers each read of the app itself, through Android's
`StorageManager.openProxyFileDescriptor`, so it knows which bytes the app got. It
sends one `fetched` line when none is missing. On the Android 14 emulator, readers of
different kinds gave this:

| What the app does | `fetched` |
| --- | --- |
| Copies the file, decodes the whole picture, or maps the file into memory | True |
| Asks for the size and the name, or never opens the file | False |
| Reads the beginning, such as the size of a picture | False, unless little is left. Android reads ahead of the app, and more after a longer read. A read of 10,000 bytes counted for a file of 20,000, and one of 65,536 bytes for a file of 130,000 |
| Reads the whole file, and then asks a person or sends nothing | True |

So `fetched` proves that the app can send the file, and not that it did. The adapter
looks at the screen for the rest.

The simpler way is to give the app the file and to look at the place that its reads
reached. That place stayed at 0 for a file that was mapped into memory and for Android's
decoder of pictures, and it stood at the end after the app had asked only for the length
of a video.

### Outcomes

| `outcome` | Meaning |
| --- | --- |
| `executed` | Android took the share. The app may still ask a person, fail to read the file, or not send it |
| `failed` | Nothing was shared. `reason` says why |
| `unknown` | The companion did not say within 10 seconds whether it sent the share, the link broke, or a client took the phone. The caller does not repeat the share, or a person may get the files twice |

| `reason` | What happened |
| --- | --- |
| `no_handler` | The package has no screen that takes this type of share, or several, or it is not installed. With several, Android would show a picker |
| `unknown_shortcut` | The app no longer has the shortcut. Android limits how many an app keeps, so an old conversation can lose its own. What an app does with one that it does not know is its own matter, so the owner does not try. Some phones print each ID as `***`. There the owner tries when the app has any shortcut |
| `locked` | The keyguard shows. The owner leaves the phone locked |
| `asleep` | The phone sleeps. The owner does not wake it. A phone whose panel alone is off does not sleep |
| `lost` | The phone does not hold a file any more, for example because Android emptied the companion's cache |
| `rejected` | Android refused to start the app's screen. `detail` has the class of the exception |
| `error` | The phone's shell refused to start the companion's screen. `detail` has its text |

`app.start` answers `done` on a phone that sleeps or shows the keyguard,
because Android starts the screen behind it. A share would reach the app there
too, and nobody could see what the app did with it.

### A share that was cut off

When a client [takes the phone](write-turn.md#a-person-takes-the-phone), the owner asks the
companion to withdraw each file that a share offered, also of a share that ended. The
companion deletes the files, and each app gets an error for its next read, also from a file
that it had opened. The companion answers after the last read that it served. So after the
answer no app gets another byte. What an app has read it keeps, and it may still send it.

A `share.send` that was cut off answers `unknown`. The owner counts a withdrawn file as lost,
so a wait for `files.fetched` ends with `lost`. A file that no share offered stays.

## What the caller has to know

- **The caller waits until the app has the file.** The app reads the file when
  it likes, which can be after a confirmation that it asks for. An app that
  opened the file reads it to its end, also after the file was deleted, unless
  [the share was cut off](#a-share-that-was-cut-off). One that
  opens it after that gets a `FileNotFoundException`, and the picture is lost. The
  caller therefore waits for [`files.fetched`](#when-the-app-has-the-file), and ends
  the block of `put_file` after that.
- **`executed` is not a sent file.** An app may show a confirmation before it
  sends, and the file goes out only after a tap. The adapter handles that
  screen in its lease, and a grant for it lists the button in `tap`.
- **The conversation stays in front.** The app does not close it after the
  share. While a conversation is in front, an app posts no notification for its
  new messages, so an adapter that reads the chat through notifications misses
  them. The caller leaves the conversation, for example with `home`, as soon as
  the app has the file, and does not hold the lease longer than that.
  A device with `idleScreen` goes home at the end of the lease too.
- **The timeout of the lease covers the share** and a confirmation, and not the
  time that the file takes to the phone. The file outlives the lease, so an app that
  opens it late still gets it while the block of `put_file` lasts.
- **A known popup is not closed first.** The owner closes
  [known popups](screen.md#known-popups) before the ops that write to a node. A
  share brings another screen to the front whatever shows.

## What was checked

The check `share` runs an owner, an adapter with a grant and the test app on the
Android 14 emulator. It covers the bytes that the app shows, several files, each
refusal, a phone that sleeps and one that is locked, an app that opens a file
late, one that reads only its beginning, a lease that ends before its file, and
the end of the files by a close, a killed adapter, a restart of the owner and one
of the companion. The check `companion-calls` covers the same link without an owner.

On one Android 14 phone, a share to one conversation of a messenger opened the
conversation and posted the picture. That trial ran before these ops existed.
None of the three ops has run on a real phone. A content URI of the media store that the
shell passed, with read access granted by the shell, failed there, because the
app could not read it. That is why the companion offers the file.

Android 15 and later narrow which app may start a screen, and no check runs
there. API 30 gives a listener no shortcut of a notification, so an adapter has
none to name.
