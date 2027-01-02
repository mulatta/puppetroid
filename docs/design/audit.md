# The audit

The owner records who did what to which phone, when, and with which result.
A record holds no message text and no phone number, because the hosts' log
stack is readable by every member of the monitoring group. What was sent
where stays in the store of the adapter that sent it, and `ref` points there.
What a program got to see of the screen, touched and typed, and what it ran in the
phone's shell with its output, is in files of its own, see [The content of an op](#the-content-of-an-op).

Each record is one JSON object on one line:

```json
{"id":1042,"time":1797750116.653,"prev":"sha256:…","kind":"op","peer":"adapter:sms","device":"phone","op":"sms.send","args":{"address":"h:a3f9…","text":"h:77c1…","text_len":42},"ref":"outbox:57","result":"executed","ms":812,"claim":"sms"}
```

| Field | Content |
| --- | --- |
| `id` | Counts up by one for each record. When the owner starts, it continues from the last record in the newest file |
| `time` | Seconds since the epoch, to the millisecond |
| `prev` | `sha256:` and the SHA-256 of the line of the record before, without its newline. `null` in the first record |
| `kind` | `op`, `maintenance`, `lease`, `hold`, `link`, `call`, `run`, `popup`, `pictures`, `outputs`, `server`, `refused`, `adb`, `audio_link`, or `pairing` |

A field that has no value is left out, except `call` in an `audio_link` record
with `event` `audio`, which is null without a call. The other fields depend on
`kind`:

| Kind | When | Fields |
| --- | --- | --- |
| `op` | The owner answers a request on its socket, refuses it, or drops it because its connection closed | `peer`, `device`, `op`, `args`, `ref`, `result`, `ms`, `count`, `adb`, `run`, `claim`, `app`, `capture`, `content` |
| `maintenance` | The same, for a [maintenance op](owner.md#maintenance-ops), and for a `lease.open` or a `script.open` that brings a `script`, and for a `service.run` | The fields of `op` |
| `lease` | A lease gets the write turn, and when that lease ends | `peer`, `device`, `event` (`opened` or `ended`), `timeout` when it opened, and `grant`, the name of the macro, when it opened with one, `why` when it ended |
| `hold` | [The hold of an agent](screen.md#the-hold-of-an-agent) begins, a client [takes the phone](write-turn.md#a-person-takes-the-phone), and when either ends | `peer`, `device`, `event` (`began`, `took` or `ended`), `taken_from`, the `peer` that had the phone, and `cut`, the op that was cut off, when a client took it, and `why` when it ended: `idle`, `done`, `timeout`, `lease`, `gone`, `unregistered`, `taken` or `returned` |
| `link` | The companion link comes up, and when a link that was up closes | `device`, `event` (`up` or `closed`), `session` when it came up, `why` when it closed |
| `call` | A call of the phone rings or is dialed, becomes active, and ends, as the companion reports it. A call of an app has no record | `device`, `event` (`ringing`, `dialed`, `answered`, or `ended`), `call`, `number`, `peer`, `why` and `ms` when it ended, `audio_in` and `audio_out` when an audio link was declared. See below |
| `run` | A reconcile run starts and ends | `device`, `event` (`start` or `end`), `findings` (their count) and `ms` at the end. An end without `findings` is a run that the owner stopped or that a client cut off by taking the phone, or one whose device left the config before its turn |
| `popup` | The owner tapped a [known popup](screen.md#known-popups) before a write | `device`, `app`, `popup` (the rule's name), `result` (`done`, `failed: <reason>`, or `unknown`), `ms` |
| `pictures` | The pictures of [the content](#the-content-of-an-op) took more bytes than `puppetroid.audit.pictureBytes`, and the owner deleted the oldest | `event` (`deleted`), `count`, and `bytes` |
| `outputs` | The same, for the outputs of `device.shell` and `service.run` and for `puppetroid.audit.outputBytes` | The fields of `pictures` |
| `server` | The owner begins to stop a warm uiautomator server, one that stayed after a phone op outside a lease, or any server when the owner itself stops | `device`, `event` (`stopped`, written before the stop, and `failed` after it when the stop failed), `why` (`idle` when its hold had ended and `serverIdle` had run out, `stopping` when the owner stops). The `adb` records of the stop name the first as their `parent` |
| `refused` | Requests came to [the client socket](owner.md#the-client-socket) on a connection without a client: with a missing or a wrong token, or before `hello`. One record counts those of a minute | `count`, and `first` and `last`, the times of the first and the last |
| `adb` | An adb command that the owner ran ends, or a long-running one starts. Repeats of a command are counted on one record | `device`, `argv`, `status`, `ms`, `parent`, and `count`, `first`, `last` on a record of repeats |
| `audio_link`, `pairing` | The audio link changes, and a pairing starts or ends | See [the audio link](audio-link.md#what-the-audit-holds) |

The fields of an `op` record:

- `peer` is `adapter:<name>` for an adapter's user, `cli:<uid>` for root, the
  owner's user, or an operator, `client:<name>` for a client, and `uid:<uid>` for a user whose adapter or
  operator entry left the config while its connection was open.
- `device` is the device of the peer's adapter, or of the client. For a CLI peer it is the
  request's `device` argument, as a keyed hash when the owner declares no such
  device, or the only device of the owner when an op that needs one names none.
  Any other request without the argument has none. An op inside
  [a lease of the CLI](owner.md#a-lease-of-the-cli) names the lease's device.
- `op` is the requested op. A request for an op that the owner does not know
  has no `op`, and its result is `error: unknown op`, because the name is
  whatever the caller sent.
- `args` holds the arguments that the op's entry in
  [`contract/public/owner.json`](../../contract/public/owner.json) names, and drops
  the others. The
  audit rule of each argument there says how to record it:

  | Rule | Recorded as | Arguments |
  | --- | --- | --- |
  | Plain | The value as given. A value of another kind than the argument's, or one that its `enum` does not list, is a keyed hash | Every argument not below, such as the `grant` of `lease.open` |
  | Place | Nothing. The place is in [the content](#the-content-of-an-op) | `x`, `y` and `at` of `input.tap`, and `from` and `to` of `input.swipe` |
  | Private | `h:` and the keyed hash | The `key` of `notifications.reply` and `notifications.act`, which can hold a chat's ID, the `shortcut` of `share.send`, which is one, the `file` of `files.put` and `files.fetched`, the `address` of `sms.send`, the `url` of `app.start`, which can hold a token or the place or chat that a shared link names, the `value` of `audit.find`, and the `screen` of a client's write, which can be anything that an agent wrote there. `audit.find` finds the writes on a screen by its name |
  | Text | The keyed hash, and the length in `<name>_len`. Neither is there when [a password field](#the-content-of-an-op) may have got the text | The `text` of `notifications.reply`, `sms.send`, and `input.text` |
  | Code | The keyed hash, and the length in `<name>_len`. For a list of words both are of the line that a shell would read. The value is in [the content](#the-content-of-an-op) | The `argv` and the `stdin` of `device.shell`, the `argv` of `service.run`, and the `script` of `lease.open` and `script.open`. Any of them can hold a password or a message |
  | Selector | The selector, with `text` and `desc` at every depth as keyed hashes | The `selector` of `screen.wait`, `input.tap`, `input.text`, and `input.swipe`, the `container` and `target` of `screen.scroll`, and the `within` of `screen.read`. When a client names a node by its `element`, the record also has the `selector` that the owner made of it |
  | Call | The value as given when it is the ID of a call that this run of the owner recorded, and otherwise the keyed hash | The `call` of `call.answer`, `call.end`, `call.audio` and `call.recording` |
  | Request | The value as given when it is 32 hex digits, and otherwise the keyed hash | The `request` of `call.dial` |
  | Digest | The value as given when it is `sha256:` and 64 hex digits, and otherwise the keyed hash | The `pcm` and the `file` of `call.recording` |
  | Count | The number of entries of a list, or of characters of a string | The `findings` of `health.report`, the `files` of `share.send`, and the `data` of `files.put` |
  | Secret | Nothing. It is not in the content, the log or an error either | The `token` of `hello` |
  | Device | Nothing in `args`, because the record's `device` holds it | The `device` of `lease.open`, `device.observe`, `device.plan`, `device.reconcile`, and `device.shell` |

  A test fails when an op of the socket has no entry.
- `result` is the outcome, such as `done` or `executed`, with the reason
  after a colon, such as `failed: no_match`. `screen.wait` gives `met` or
  `not met`, a `screen.scroll` that is `done` gives `found` or `not found`,
  `device.shell` and `service.run` give `exit` and the status, `audit.verify` gives `intact` or
  `broken: id` and the ID, `audit.find` gives `found` or `not found`, and an op
  without an outcome gives `ok`. A refusal is `error:` and the error that the
  caller got, without a value that the caller sent: an adapter that is not
  registered reads `no adapter 'x' is registered`, and the record says `no
  adapter of this name is registered`. When a command on the phone fails, the
  error can repeat what the command got, so for an op that was given a private,
  text or selector argument the record says `the command failed`. A request whose connection closed before its answer is
  `cancelled`.
- `count` is the number of nodes of `screen.read` and `screen.wait`, the
  number of rows of `sms.read`, and the number of findings of `device.plan`
  and `device.reconcile`. The record does not hold what a read returned. For the
  screen and for `device.shell` that is in [the content](#the-content-of-an-op). A toast can name a person or a
  booking, so the record of `screen.toast` is `ok` with or without one.
- `ms` is the time from the request to its answer.
- `adb` lists the ids of the `adb` records of the commands that the op ran,
  such as the start of the uiautomator server or the commands of
  `app.start`. The op record comes after them, because it is written when
  the op ends.
- `run` is the id of the `start` record of the run that `device.reconcile`
  asked for. That run's commands are listed by their `parent`, not in `adb`.
- `claim` is the key of the claim that an op which acts needed, such as
  `sms` or `notifications/com.kakao.talk`, whether the op ran or was
  refused. The package is recorded in clear, as `app.start` records its
  package, because it names an app and not a person. An op for which the
  owner named no package, such as one with a stale session, has no `claim`.
- `app` is the package of the window in front, for a phone op. It is the answer to the owner's
  last question before the op touched the phone, or the app that a read showed.
  An op that ended with `outside_grant` names the app that was in its way,
  which the adapter does not learn. An op that asked the phone nothing, such as
  one that the gate refused, has none, and so has one whose question failed.
- `capture` is there when `screen.capture` answered a picture: its `id`, which `at` of a
  later `input.tap` of an adapter names, the keyed `hash` of its base64, and its size in `bytes`. The
  picture is part of [the content](#the-content-of-an-op).
- `saw` is there for a write on the screen. It is the `id` of the record whose answer
  gave the caller the screen that it acted on. For a client it is the record of the
  screen that the write names, over any of its connections, so the owner guesses nothing.
  For an adapter it is the picture that `at` names, or the
  `record` that the caller gave back as `saw`, or otherwise the last nodes or picture
  that the connection got of the device. A `screen.wait` that found no node showed
  none.
  A write without `saw` in its record acted on no screen that the connection got, or on one
  of an app that the client may not use. The argument itself is in `args` as the caller
  sent it.
- `content` is the hash of [the content](#the-content-of-an-op) of the
  same op.

### The content of an op

A person must be able to see what a program saw. So the owner keeps what each
phone op gave its caller, in the form that the caller got: nodes as nodes, and a
picture as the same picture. It keeps what `device.shell` and `service.run` gave as well, whatever the
command was, because the owner cannot tell a dump of the screen from another output.
The rule has no exception by caller. It holds for an
adapter with the screen, for a macro, and for the CLI alike.

A selector, a link, a typed text, a command and a script are keyed hashes in the
record, and the place of a touch is not in it at all. The owner keeps them in clear beside what it showed:

```json
{"id":1042,"salt":"9f…","content":{"args":{"selector":{"text":"보내기"}},"touched":{"text":"보내기","bounds":[900,2200,1040,2300]},"read":{"app":"org.example.notes","nodes":[{"text":"장보기","class":"android.widget.TextView","bounds":[40,300,1040,380],"enabled":true}]}}}
```

| Field | Content |
| --- | --- |
| `id` | The `id` of the record |
| `salt` | 16 random bytes. The hash of a short text would otherwise give it away |
| `args` | The arguments that the record holds as keyed hashes, and the places `x` and `y`, `at`, `from` and `to`. The text of `input.text` is here only when the owner saw that its field is no password field. A step of a selector has no `text` when its `class` is an input field or its whole text is the `•••` that Android shows for a password, with or without the last letter, since the length of a password is in it |
| `touched` | The text, the description and the `bounds` of the node that a tap, a swipe or a typed text went to. The text of an input field and a text of `•••` are left out, for the same reason. An op that names a point has none |
| `password` | `true` when the text went to a password field |
| `read` | The `app` and the nodes that the answer held, with each field that is not empty or false. The `element` of a node and the `before` of a client's answer are not here. The record of `saw` has the nodes of `before`. A node of another app names its `package`. A password field has no text, and `password` is `true` |
| `matches` | The nodes of an `ambiguous` or a `disabled` answer, like `read` |
| `picture` | For `screen.capture`, the `sha256` of the JPEG, its size in `bytes`, its `width` and `height`, and the `top` and the `screen` of the phone that it shows, in the phone's pixels |
| `output` | For `device.shell` and `service.run`, the `sha256` and the size in `bytes` of the file that holds its standard output and its standard error. An op that gave neither has none |
| `window` | The answer of `screen.info` |
| `toast` | The text of `screen.toast` |

A field without a value is left out. An op without any of them has no content.

**What the owner cannot keep, it does not give.** It answers an op after the record and
its content are on the disk. When they are not, a read, a capture or a toast is the
error `audit unavailable:`. A write that ran keeps its outcome, and its screen is left
out with `unread` `not_recorded`. A `device.shell` or a `service.run` that ran keeps its `status`, and has
`unread` `not_recorded` in place of its output. When only the content failed, the record still says
`ok`, and `puppetroid audit show` says that the content, the picture or the output is not there.

A command, its input and a script are here as the caller sent them, with any password
that is written in them. The owner cannot tell a password in them from another word.

- The line goes to `/var/lib/puppetroid/audit/content-YYYY-MM-DD.jsonl`, by the
  day of the record in UTC. Only the owner's user can read it. It never goes to
  journald.
- `content` in the record is `sha256:` and the SHA-256 of the line, so the chain
  of the records also shows a change of a line.
- The thread that writes the records writes the line first. When it cannot,
  the audit is unavailable, as when a record cannot be written.
- A picture goes to `pictures-YYYY-MM-DD/<sha256>.jpg` beside the line, as the bytes
  that the caller got. The same picture of a day is kept once. The line names its hash,
  so the chain of the records also shows a change of a picture.
- An output goes to `outputs-YYYY-MM-DD/<sha256>.json` in the same way, as an object
  with `stdout` and `stderr`.
- `puppetroid.audit.pictureBytes` says how many bytes all pictures may take together,
  2 GB without it, and `puppetroid.audit.outputBytes` the same for the outputs, 500 MB
  without it. Each file counts as whole blocks of 4096 bytes. With each file that it
  writes, the owner deletes the oldest over the limit, and within a minute, or when it stops, it leaves a
  `pictures` or an `outputs` record. The lines stay, and no limit binds them. Each
  limit stands alone, so outputs do not push out pictures. With one limit for both, 50
  outputs of 500 kB pushed out 100 pictures of 200 kB.
- `puppetroid.audit.contentDays` says for how many days the owner keeps a line, a picture and an output,
  30 without it. The owner deletes the file of a day when more days than that have
  passed. The record stays. When the owner cannot delete a file, it logs so once and tries
  again each minute.
- `puppetroid audit show <id> --picture` prints an SVG of the picture. For a touch it is
  the picture of `saw`, with the place of the touch drawn over it: a circle, a line for a
  swipe, or a box around the node that a selector named. The file of the picture stays
  as it was. The place is the one that the caller asked for, and `result` says whether
  the phone took it. A place on the status bar, which the picture leaves out, is drawn
  above it. When the content of the touch is gone, the command says so, and so does the
  drawing.
- `puppetroid audit show <id>` prints a record with its content, for root, the
  operators and a client with `audit`. It asks the owner with `audit.content`, which checks the hash and
  leaves a record of its own. When there is no content, it says whether the record
  has none, the days are over, or the line was changed or is missing.

Before it types, the owner reads the screen once more to
learn whether the field is a password field. When it cannot tell, because no
node or several nodes match, it keeps neither the text nor its keyed hash and its
length. It relies on the app here: an app that does not mark its field as a
password field, or that shows the password in another node, has it kept. So has an app that swaps the
field for a password field between the read and the typing, when the selector
matches both.

The fields of a `call` record:

```json
{"id":2051,"time":1800000000.000,"prev":"sha256:…","kind":"call","device":"phone","event":"ended","call":"c7","number":"h:a3f9…","peer":"adapter:calls","why":"adapter","ms":184200,"audio_in":2947200,"audio_out":2947200}
```

- `call` is the ID that the [call ops](calls.md#call-ops) use.
- `number` is the other party's number as its keyed hash, the hash that
  `audit.find` computes. A call without a number has none. The number in
  clear reaches neither the files nor the journal, and the owner logs no
  line that holds it.
- `peer` is the adapter whose `call.answer` or `call.dial` holds the call. A call
  without a holder has none. When a call becomes active while an answer that the
  phone then refuses is on its way, `answered` names the adapter, its `call.answer`
  is recorded as refused, and `ended` names nobody. A call that the last owner
  answered names nobody either.
- `why` says who ended the call, as the `ended` event of
  [the call ops](calls.md#call-ops) says it.
- `ms` is the time from the moment the call became active to its end, as the
  companion measured it. A call that never became active has none.
- `audio_in` counts the bytes of audio that came from the phone while an
  adapter held the active call, and `audio_out` the bytes that went to it. The
  owner sends silence where the adapter gave nothing, and counts it, so the
  two are equal. Bytes that came while no adapter had the audio open count
  too. A call on a device without an audio link has neither, and so has a
  call that no adapter held while it was active. No record and no log line
  holds audio.
- `call.answer`, `call.end` and `call.audio` are ops, so each also leaves an
  `op` record, whose `args` hold the `call` in plain when a `call` record of
  the same run of the owner has it. Any other value is a keyed hash, because
  nothing says that it is the ID of a call. After a restart of the owner this
  is so for a call of an earlier run, and `audit find <id>` finds it. The
  record of a `call.dial` holds the `number` as its keyed hash, as `sms.send`
  holds its `address`, and the `request` in plain when it is one.
- The record of a `call.recording` holds the two hashes of a recording that
  the adapter keeps, whether the recording is `closed` or `cut`, and how much
  it lacks, in plain. Its `ref` names the recording in the adapter's store. See [Recordings of a call](calls.md#recordings-of-a-call).

The fields of an `adb` record:

- `argv` is the command after `adb -s <serial>`, so the serial is never
  recorded. A shell command is recorded as its words before the owner joins
  them into one line for the phone's shell, and a command that the owner
  writes to the shell's standard input, which keeps a Wi-Fi passphrase out of
  the host's process list, is recorded the same way. The command of
  `device.shell` is the caller's, so its `adb` record holds the keyed hash that
  `argv` has in the op's `maintenance` record, and nothing of the input. The commands that start the uiautomator server and the panel's
  scrcpy server, and the one that waits for the boot, are recorded as one
  line. None of them holds a private word.
- `status` is the exit status. A command that ran past its timeout gives
  `timed out`, one that [a take](write-turn.md#a-person-takes-the-phone) cut off gives
  `cut off`, one that adb could not start gives `error:` and the error, and
  one that keeps running, such as the uiautomator server or the panel's
  scrcpy server, gives `started` when it starts.
- `ms` is the time the command took, or the time it took to start.
- `parent` is the id of the earlier record that the command ran under: the
  `start` of its reconcile run, the `opened` record of the lease whose op ran
  it, the `ended` record of the lease whose end stopped the uiautomator
  server and pressed home, or the `server` record of the stop of a warm
  server. A command that opens the companion link, checks
  the panel between runs, or runs for a request outside a lease, such as
  `device.shell` or `device.plan`, has no parent. The
  `maintenance` record of a `device.shell` lists its commands in `adb`, and
  they are never counted as repeats.

  Which words of a shell command are private is in `COMMANDS` of
  `src/puppetroid/audit.py`, by the words the command starts with. A private
  word is recorded as its keyed hash:

  | Command | Private words |
  | --- | --- |
  | `cmd wifi add-suggestion` | The network's name and passphrase |
  | `cmd wifi remove-suggestion` | The network's name |
  | `am broadcast`, `am start-foreground-service` | The value of the extras `--es token` and `--es address`: the token that the companion answers with and the address of the link's socket, wherever they stand among the extras |
  | `am start`, `cmd package resolve-activity` | The word after `-d`: the `url` of `app.start` |
  | `am start` | The value of the extra `--es share`: the conversation, and the files with their names |

  `ADB` names each method of `Adb` that runs a command, `run_shell` of
  `device.shell` among them, and says whether its words are plain, looked up
  in `COMMANDS`, or private by position. `reverse` and `unreverse` record the
  link's address as its keyed hash, the same hash as in the start, so a
  reverse can be tied to its link. A test fails when a method has no row.
  The owner never types text with `input text`, so no command carries a
  message.
- `count`, `first` and `last` are on a record of repeats. A command is a
  repeat when the last command of the device with the same `argv` ran under
  the same parent and gave the same `status`, and since then the device ran no
  command under another parent outside an op. A repeat has no record of its
  own. The owner counts the repeats and writes one record for them, with their
  number in `count`, the time of the first and the last in `first` and `last`,
  and the longest time one of them took in `ms`. Its `time` is when the owner
  wrote it. So a record with no `count` stands for one command, and a record
  of repeats for `count` of them. The owner writes the record of repeats when
  the command gives another status, when a command of the device outside an op
  runs under another parent, before the next `run` or `lease` record of the
  device, an hour after the first repeat at the latest, and when it stops. The
  first command is written at once, so a poll whose result changes shows the
  change in the record after it, and every record of repeats follows a record
  of the same command. The panel check every 10 seconds runs `get-state` and
  `dumpsys` again and again this way, and so does the wait for the uiautomator
  server to stop, which asks `ps` every 0.2 seconds. The commands of an op are
  never counted, so each id in an op's `adb` names one command.

A keyed hash is the first 32 hex digits of the HMAC-SHA256 of the value with
the host's key. The same number gives the same hash on one host, so an
operator who holds the key finds every record that names it. Someone without
the key cannot hash a list of numbers to find one. With no
`audit.hashKeyFile`, the owner picks a random key at each start and logs
that a hash matches only records since that start.

The owner writes each record before it answers the request, so an answer that
a caller saw always has its record. Only the requests that a `refused` record
counts are answered before it, and an owner that is killed loses the count of the
last minute. The adb commands run in threads, so the
owner numbers and chains one record at a time. It writes the record to two
places:

- `/var/lib/puppetroid/audit/metadata-YYYY-MM.jsonl`, by the month of
  `time` in UTC. Only the owner's user can read it. One thread writes the
  file. It appends the records that wait for it, in the order of their ids,
  with one write, and then calls `fsync` once. When the write or the
  `fsync` fails, the thread cuts the file back to its size before the
  write, so a full disk leaves no part of a record in the file. The answer
  to a request waits until that thread has written the request's record.
  The owner's event loop does not wait for the disk, so the record of one
  adapter does not delay the op of another. The first record of a month
  deletes the files of months more than three months before it, so in
  December the files of September to December remain. `prev` links the
  first record of a month to the last one of the month before.
- journald, as `MESSAGE` with `SYSLOG_IDENTIFIER=puppetroid-audit`. The
  hosts' fluent-bit forwards `MESSAGE` and a few other fields, so the whole
  record must sit in `MESSAGE`. The owner writes one datagram to
  `/run/systemd/journal/socket` in journald's native protocol. That needs
  neither a process per record, as `systemd-cat` would, nor a library. The
  owner does not wait for journald. A datagram that journald's queue has no
  room for is a record that could not be written there.

The owner does not wait for journald with its log lines either, and neither do
the services of the chat adapters, the call service and the audio helper. Each
of them writes a log line to its standard error, which journald reads from a
stream socket, in one `pwritev2` call with `RWF_NOWAIT`. A line that the
socket has no room for is dropped. The next line that the socket takes follows
a line that says how many lines were dropped. When the socket takes only a
part of a line, the rest of that line goes out before any later line, and a
line that arrives before then is dropped. Three kinds of output on the same
standard error still wait for journald: a traceback that Python prints, an
exception that asyncio reports because no code handled it, and the output of
the adb server, which inherits the owner's standard error. Only a socket or a
pipe is written without waiting. A regular file or a terminal gets a write
that waits, since a file system may answer `RWF_NOWAIT` with "try again" for a
write it would only delay, and the line would be lost. So does every file on a
system without `RWF_NOWAIT`, such as macOS.

A line that is removed or changed breaks the chain at the record after it.
The last line of the newest file has no record after it, so only the owner,
which holds the last record it wrote, sees its removal, and only until it
restarts. A power loss can cut the last record short. When the newest file
ends in a line that is not a record, the owner cuts that line off, logs how
many bytes it dropped, and goes on from the record before it, so a lost power
supply does not keep the phone's adapters down. Root on the host can still
reach the adb server's socket and stop the owner, and the records show such
an act only as a gap. [What the host's operator adds](../guide/host-and-phone.md#what-the-hosts-operator-adds-to-the-audit)
says what closes that gap from outside.

## When the file cannot be written

A record that journald does not take is still written to the file, and the
owner logs the failure. The owner never waits for journald, and a full
journal refuses nothing.

While the month's file takes no record, for example on a full disk, the owner
refuses each new request for an op that takes the write turn, writes the
screen, runs a command of a service, or acts on a channel:

| Kind | Ops |
| --- | --- |
| Takes the write turn | `lease.open`, `device.reconcile`, `device.shell`, `notifications.act` |
| Writes the screen, inside a lease or with `seen` | `app.start`, `screen.scroll`, `input.tap`, `input.text`, `input.key`, `input.swipe` |
| Runs a command of a service | `service.run` |
| Acts on a channel | Every op with a claim: `notifications.reply`, `notifications.act`, `share.send`, `sms.send`, `call.answer`, `call.dial`, `call.end`, `call.audio`, `call.recording` |

The error is `audit unavailable:` and the error of the file, and the owner
refuses the op before it takes the turn or sends anything to the phone. The
refusal writes its record like any other refusal. Every other op stays open,
`lease.close` among them, so a lease that was open can still give the turn
back. An op that shows the screen runs and answers the same error, because
[what the owner cannot keep, it does not give](#the-content-of-an-op). An op that the
owner admitted before the file failed cannot be undone. It runs to its end
and gets its answer.

The state starts when a write to the file fails, and it ends at the next
record that the file takes. Every request writes a record, a refused one
included, so the record of the first request after the disk has room again
ends the state. That request is still answered by the state that it met. The
owner logs one line when the state starts and one when it ends, and each
device's `status.json` shows the state. The file takes no record while its
file system has no free block, even one that would fit in the free end of
the file's last block, so a short record cannot end the state on a full disk
and let an op that acts run without room for its own record. The periodic
reconcile run and the return to `idleScreen` after a lease are not
requests, and they still run while the file fails.

A record that the file did not take is missing from it, and the ids go on in
the owner. `audit.verify` names the first missing id as the break, and the
journal holds the missing records when journald took them.

## Checking the audit

Only the owner's user reads the files, and the hash key is a credential of
the owner's unit. Three ops let root and the operators check the files,
search them and read [the content of an op](#the-content-of-an-op) through the owner, so the files and the key stay closed to
everyone else. A group that could read them would let an operator read
every record and the key itself, and hash numbers without a record of it.
Through the owner, each check and each search is a record. Only a CLI peer and
a client with `audit` get an answer, and an adapter gets an error. A client finds
and reads the records of its own phone alone, see
[The client socket](owner.md#the-client-socket).

[The reference of the owner's ops](../reference/owner.md) lists `audit.verify`,
`audit.find` and `audit.content`: who may call each, its claim, its write turn, its arguments
and its result.

- `audit.verify` reads the files of the months kept, in order, up to the
  record that the owner wrote last when the request came, and checks that line
  against that record too. A record whose `prev` is not the hash of the line
  before it shows that the line before it was changed, when the two ids follow
  each other, or else that the ids between them are missing. A line that is
  not a JSON record is named by the id after the last good one. When it is the
  first line of the files, no good one comes before it, and `id` is null.
- The first record in the files points to a line that the retention deleted.
  That is no break when the record lies in the oldest month that the
  retention keeps, the third month before the newest file. In a later month
  it is a break, because the retention keeps the month of the line that it
  points to. So when the owner wrote nothing in the oldest month that the
  retention keeps, the start of the files shows a break until that month
  ages out. A cut of the first lines of the
  oldest file looks the same as the retention, and `audit.verify` cannot
  tell the two apart.
- `audit.find` hashes `value` as a record does and returns each line in
  which that hash stands as a JSON string, in any field: the `address` of
  `sms.send`, the `text` of a reply or of typed text, a selector, or a word of
  an adb command. A number finds the `sms.send` records to it and the `call`
  records of its calls. A reply
  through a notification names the notification's `key` and the text, not
  the chat, so its text finds it and a chat ID does not.
- The record of `audit.find` holds `value` as its keyed hash, like a private
  argument of any op, so a later search for the same value lists the searches
  before it. `puppetroid audit find` reads the value on standard input, so it
  stays out of shell history and the process list.
- `audit.content` takes the `id` of a record. An operator finds the ids in the
  log stack, by `peer`, `ref`, `app` or time.
- The three ops read the files in a thread, and the socket goes on serving while
  they run.
