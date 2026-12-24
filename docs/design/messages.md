# Media and SMS

A message reaches an adapter as a notification or as a row of the phone's SMS
store. [The socket](owner.md#the-socket) describes the notifications. This
page describes the files that a notification's message carries, and the SMS
ops.

## Media of a message

A messenger was seen to put a picture into its notification as a content URI
on the `MessagingStyle` message, with the MIME type `image/` and nothing after
the slash. The message's text was a fixed phrase, so the picture itself has to
reach the adapter. An emoticon came with a URI of the same provider. Three
facts shape how the file reaches the adapter:

- Android lets only a notification listener read such a URI. `adb shell
  content read` was refused on the phone, and
  [the trust boundary](boundary.md) allows no second path, so the owner never
  reads the phone's storage through adb in place of the companion.
- The access ends with the notification. `NotificationManagerService` of
  Android 14 grants a listener the URIs of a notification before it tells the
  listener of the post, and destroys the grant right after it told the
  listeners of the removal. Read from the source, not checked on a phone.
- The messenger removes its notification as soon as a reply or a mark-read
  goes out.

So the companion reads the file when the notification arrives, and sends the
bytes to the owner ahead of the `posted` line. The owner holds the bytes
before any adapter hears of the notification, and so before an adapter can
make the app remove it. The bytes are never part of the `posted` event, which
stays small.

Each entry of `messages` has a `media` field. It is null when the message
carries no URI, and otherwise one of these two objects:

```json
{"state": "ready", "id": "m7", "uri": "content://…", "mime": "image/jpeg", "size": 48213, "sha256": "…"}
```

```json
{"state": "failed", "uri": "content://…", "mime": "image/", "reason": "unreadable", "detail": "SecurityException"}
```

| Field | Content |
| --- | --- |
| `state` | `ready` when the owner holds the bytes, and `failed` when it does not |
| `id` | The name of the file within its session, which `notifications.media` takes |
| `uri` | The URI as the notification gave it, or null when it is longer than 1024 characters |
| `mime` | The MIME type as the notification gave it, or null. The owner completes a type that has no subtype, which is null or ends in `/` or `/*`, from the first bytes of a ready file when they are those of a JPEG, a PNG, a GIF, or a WebP of the same main type. Every other type passes as given. The owner uses the bytes because it holds them, and a resolver would only repeat what the app says |
| `size`, `sha256` | The number of bytes and their SHA-256 in hex, as the companion read them. The owner keeps a file only when the bytes that arrived match both |
| `reason` | Why there are no bytes. See the next table |
| `detail` | With `unreadable`, the companion's text: the class of the exception such as `SecurityException` or `FileNotFoundException`, `timeout`, or `not a content URI` |

| `reason` | Who decided | What happened |
| --- | --- | --- |
| `unreadable` | The companion | The resolver refused the URI, the read broke, or the URI has another scheme than `content`. Also when the files of one notification were not all read within 10 seconds, for each file that was not |
| `too_large` | The companion, or the owner | The file is larger than `media.maxFileBytes`. The companion stops reading at the limit and sends nothing |
| `dropped` | The companion, or the owner | The file was read, and it was the oldest when the kept files passed `media.maxTotalBytes` |
| `lost` | The owner | The bytes did not arrive whole. A piece was missing, or the size or the hash differed |
| `expired` | The owner | The owner kept the file for longer than `media.maxAge` |

A file that fails never drops its event or holds it back for longer than the
10 seconds, and no reason is worth another try. An entry is true at the time
its event is sent. When the owner drops a file of a notification that it still
holds, it changes the entry, so an adapter that subscribes later reads
`failed`. It sends no event for that. An adapter that already has the event
learns of it when `notifications.media` is refused.

An adapter reads a ready file with `notifications.media`, in the table of
[The socket](owner.md#the-socket). The op keeps nothing between two calls, so an
adapter may ask for a piece again. A response with 180000 bytes is a line of
about 240000 bytes. `Connection.media` of `puppetroid.adapter` reads every
piece and raises `Mismatch` unless the size and the hash match the entry.

The owner serves an adapter the files of its own packages only, and only until
that adapter acknowledges the notification. `notifications.ack` says that the
adapter stored what it needs, so an adapter reads a file before it
acknowledges its event.

The bytes are kept in two places:

| Where | How | Until |
| --- | --- | --- |
| The phone | A file in the companion's cache directory | The owner's `ack` covers the notification, the notification is dropped as the oldest of 500, or the file is dropped as the oldest past `media.maxTotalBytes`. A new process of the companion deletes what an earlier one left when it reads its first file |
| The owner | In memory, with the notification. Never on disk | This notification and each older one of the session, of any package, was acknowledged by every adapter that reads its package, the notification is dropped as the oldest of 500, the file is the oldest past `media.maxTotalBytes`, or it is older than `media.maxAge` when the owner next looks: when a notification arrives, an adapter subscribes or reads a file, or the limits change |

An adapter that connects later gets the event with its file for as long as
both rows hold. The total counts the files of one device. The companion
applies it to the files of its session, and the owner to those of every
session of the device that it still holds. The companion keeps its copy until
the `ack`, so a link that breaks midway, or an owner that restarts, gets the
file whole again with its notification. The owner throws away the pieces of a
link that broke.

The owner tells the companion the device's `media.maxFileBytes` and
`media.maxTotalBytes` with `limits`, after each `hello` and after a reload that
changes them. Until its first `limits` a companion uses the defaults.

On one host and one Android 14 phone, 10 MiB in base64 crossed a unix socket
in about 0.2 seconds and USB in about 0.4 seconds. The encoding is not the
limit, so the design has no binary framing and no compression. In the flake
check `notifications`, 1 MiB took 0.33 to 0.34 seconds in three runs, from the
post on the emulator to the last byte at the test adapter. A file of 4096
bytes took 0.27 to 0.28 seconds on the same path in two of those runs, so the
megabyte costs about 0.06 seconds. The rest is what every notification costs
there, most of it the time that Android holds a notification for its
assistant. The check fails above 5 seconds, the time after which the owner
opens a new link, so a transfer that only ends on a second link fails it.

These things are not covered:

- A notification that its app removes right after posting it never reaches a
  listener, so no file of it is read. Android holds a notification for its
  assistant before listeners get it, and a removal in that time ends it there.
  On the Android 14 emulator none of ten such notifications arrived.
- The same messenger gave no URI for a message with several pictures and for
  a video, only a phrase, and downloaded nothing. Their entries have a null
  `media`.
- An app that lists every unread message in one notification names the same
  picture again in each later notification of the chat. The companion reads it
  again under a new `id`. An adapter that keeps the `sha256` need not read it
  again.
- The companion reads the files of every app's notifications, as it sends
  their texts, and the owner drops those of a package that no adapter reads.
- A picture on the notification itself, such as the one of a big picture
  style, is a bitmap and not a URI. The companion does not send it.

## SMS ops

A message that reaches an adapter only through its notification is lost when
the phone removes the notification first, or never shows it. The phone's SMS
store keeps every SMS and MMS that the phone received or sent, so the SMS ops
read that store through [the companion](companion.md#the-companion) and send through
Android's SMS manager. They need no lease, because they do not touch the
screen. They need `hello` with an adapter whose `requires` sets `sms`. Any
other adapter gets the error `adapter '<name>' requires no sms` from each of
them, the same kind of refusal that the ops on notifications give. Several
adapters may read the store, but only the adapter that claims `sms` may call
`sms.send`. Another one gets `adapter '<name>' holds no claim sms`, and
nothing is sent.

| Op | Arguments | Result |
| --- | --- | --- |
| `sms.read` | `after`: `{"sms": id, "mms": id}`, the last row of each table that the adapter holds, 0 for none. `limit`: from 1 to 1000, which is also the default | `rows`, oldest first. An error when the link is down or closes before the answer, with the `reason` `not_connected`. An error without a `reason` when the companion gave no answer within 30 seconds, or when it could not read, such as `SecurityException` without `READ_SMS` |
| `sms.media` | `part`: the `part` of an entry in a row's `media`. `offset`: the byte to start at, from 0 to the part's size | `data`: at most 180000 bytes from `offset`, in base64. `last`: true when they end the part. An error when the phone gave no bytes, see below |
| `sms.subscribe` | None | `{}`, followed by a `row` event each time the companion sees a new row, and one for each table that has a row each time the link comes up |
| `sms.send` | `address`, `text`. Neither is empty | `outcome`, see below |

A row is one SMS or one MMS:

```json
{"table": "sms", "id": 7, "thread_id": 2, "address": "…", "date": 1000, "type": "inbox", "body": "…", "media": []}
```

| Field | Content |
| --- | --- |
| `table` | `sms` or `mms`. Each table of the store numbers its rows on its own |
| `id` | The row's `_id` in its table |
| `thread_id` | The conversation that Android files the row under. The SMS and MMS of one conversation share it |
| `address` | The other party: the sender of a received row, the recipient of a sent SMS, and the first recipient of a sent MMS. Null when the store has none |
| `date` | Milliseconds since the epoch. The store keeps the date of an MMS in seconds, and the companion multiplies it |
| `type` | `inbox` or `sent` |
| `body` | The text. For an MMS, its `text/plain` parts joined by line breaks, or null when it has none. A text past 30000 characters is cut there, so that one row always fits on a line of the link |
| `media` | For an MMS, its parts other than `text/plain` and SMIL, each `{"part", "mime", "name"}`: the part's `_id`, its content type, and its file name or null. Empty for an SMS |

The companion reads each table in the order of its ids and merges the two by
date. The rows of one read are therefore the first rows of each table after
its id, and the last `id` of each table among them is where the next read
starts. A read returns fewer rows than `limit` when more would not fit on one
line of the link, so an adapter reads again until a read returns none.

Android writes an MMS in steps. `PduPersister` of Android 14 and of the AOSP
app Messaging inserts the row, then moves the parts to it in one update, then
inserts the addresses. The provider tells an observer of the row only. A read
between two steps would return the MMS without its sender or its parts, and the
adapter's cursor would then pass it for good. So a read returns an MMS once it
has its address and a part other than SMIL. Before that it leaves out this row
and every later MMS, and no SMS. The companion looks at the row again every 250
milliseconds and sends `row` once the MMS is whole. An MMS may truly have no
sender or no part, so after 30 seconds the companion gives up: a read then
returns this row and each MMS that was in the store when the wait began as they
are. The companion logs the wait with the row's id. An app that writes the
address before the last part would still get its MMS read too early. None of the
writers whose source was read does that: the two above, Android's backup agent,
and the import of Fossify Messages.

A read returns rows of the types inbox and sent only. A draft, a row in the
outbox or queued to leave, a failed row, and an MMS that the phone has not
downloaded are left out. Android writes an SMS that `sms.send` sent only after
the radio's result, as sent. The phone's own SMS app writes a message that a
person sends on the phone to the outbox first and marks it sent afterwards. A
reader that a later row moved past its id by then never reads it.

`sms.media` returns the bytes of a part that `media` names, in the form of
`notifications.media`. The phone's SMS store keeps the part, so the companion
opens it for each piece and holds no copy, and the owner passes the piece on.
Nothing is held between two calls. A read that a closed link ended therefore
goes on from its `offset` on the next link. The op needs no claim, because it
changes nothing on the phone. A refused read has one of these as its `reason`:

| `reason` | What happened |
| --- | --- |
| `not_connected` | The link is down, or it closed before the answer |
| `gone` | The store has no such part, or the part belongs to a row that `sms.read` leaves out, such as a draft |
| `too_large` | The part is larger than `media.maxFileBytes`. The companion reads none of it |
| `unreadable` | Android refused the part or the read broke. The error names the class of the exception, such as `SecurityException` without `READ_SMS` |
| `lost` | The bytes did not arrive whole |

An error without a `reason` means that the companion did not answer within 30
seconds.

Android lets the companion read a part, though it is not the default SMS app.
The provider of the SMS store asks for `READ_SMS` alone to open one. It gives
an app that is not the default one a view of the rows without drafts, but it
opens the part of any row, so the companion checks the row by itself. Both are
read from the source of Android 14. In the VM the companion read a part whole
while another app was the default SMS app.

`sms.subscribe` sends an event when the newest row of a table changes:

```json
{"event": "row", "table": "sms", "id": 8}
```

The companion watches `content://sms`, `content://mms`, and `content://mms-sms`
with a content observer, because Android announces an MMS that was sent only on
the last one. It checks both tables on each change, and again a second after
Android's `SMS_RECEIVED` broadcast. Each time the highest id of a table rises, it
sends that id. It also sends the highest id of
each table when a link comes up, because a row may have come while no link was
up, or on a link that was already dead. It sends the highest id of the MMS table
again when an MMS that a read left out can be read. So an event may name a row
that the adapter holds. The event carries no content,
and the adapter reads from its own ids with `sms.read`. An event is not kept,
so an adapter subscribes first and then reads what it missed. One connection
holds one SMS subscription, beside its notification subscription.

`sms.send` has one of three outcomes, as a reply does:

| Outcome | Meaning |
| --- | --- |
| `executed` | The radio accepted every part of the SMS, or the carrier's MMS server (MMSC) accepted the MMS. A text that leaves as a multipart SMS waits for its last part. It does not say that the message arrived |
| `failed` | `reason` is `no_service`, `radio_off`, `null_pdu`, or `generic_failure` when the radio refused a part or Android refused the send, and the owner's `not_connected` when no link was up. A failure from the companion has `detail`: `result <code>` with the radio's result code, or the class of the exception that Android raised. Every code other than the three named ones, and every exception, is `generic_failure`. For the codes of an MMS, see below |
| `unknown` | The link broke, or 180 seconds passed, before the result, or Android could not tell whether the MMSC took the MMS. The message may still leave |

The owner never repeats a send. An adapter must not repeat one whose outcome is
`unknown`, or a person may get the same text twice.

A long text leaves as a multipart SMS or as one MMS, as the phone's carrier
asks. The companion reads `SmsManager.getCarrierConfigValues()` for each send
and follows the rule of the AOSP app Messaging, in its `MessageTextStats`. With
`enabledMMS`, a text leaves as an MMS when one of these is true:

- It needs more segments than `smsToMmsTextThreshold`. If the value is not
  above 0, the number of segments does not matter. A carrier that sets both
  `enableMultipartSMS` and `sendMultipartSmsAsSeparateMessages` to false takes
  one segment at most.
- It is longer than `smsToMmsTextLengthThreshold`, if that value is above 0.
  The length counts the code units of the whole text: septets when the GSM
  alphabet holds the text, and otherwise UTF-16 units. For UTF-16 units half of
  the value applies, so with 80 a Korean text of 41 characters is an MMS.
  Messaging does not halve the value for a text of three segments or more, and
  the companion follows it there too.

The companion logs the values and the choice under the tag `puppetroid`. The
MMS has one text part in UTF-8, no subject, and no SMIL. A send that fails as an
MMS is not repeated as an SMS.

An app that is not the default SMS app may send an MMS. `MmsServiceBroker` of
Android 14 asks for the permission `SEND_SMS` and its app op, which the
companion has for SMS. Android's `MmsService` then reads the message from a
provider of the companion, brings up the carrier's MMS network, and posts the
message. The outcome of an MMS follows its result:

| Result | Outcome |
| --- | --- |
| `RESULT_OK` with the response status Ok from the MMSC | `executed` |
| `RESULT_OK` with another response status | `failed`, `generic_failure`, and `response status <status>` as `detail` |
| `RESULT_OK` without a response status | `unknown` |
| `MMS_ERROR_NO_DATA_NETWORK`, `MMS_ERROR_DATA_DISABLED` | `failed`, `no_service`, and `result <code>` as `detail` |
| `MMS_ERROR_INVALID_APN`, `MMS_ERROR_IO_ERROR`, `MMS_ERROR_CONFIGURATION_ERROR`, `MMS_ERROR_INVALID_SUBSCRIPTION_ID`, `MMS_ERROR_INACTIVE_SUBSCRIPTION`, `RESULT_NO_DEFAULT_SMS_APP` | `failed`, `generic_failure`, and `result <code>` as `detail` |
| Any other code, such as `MMS_ERROR_HTTP_FAILURE` or `MMS_ERROR_UNABLE_CONNECT_MMS` | `unknown` |

Those two codes are `unknown` because `MmsService` posts the same message up to
three times when a request breaks. The MMSC may have taken the first one before
its answer was lost, and a later try may then find no network. The three
requests carry one transaction ID, by which the MMSC can tell that they are one
message.

`MmsService` gives the connection and the answer 60 seconds each by default,
after the network is up, so the owner waits 180 seconds for a result. The
service itself waits up to 30 minutes for the network. An MMS that was sent
without coverage is therefore `unknown` after 180 seconds, and leaves when
coverage returns within that time. In the emulator, an MMS sent in airplane mode
left as soon as the mode ended. Android offers no call that takes it back. A
send that waits for its result holds back the later sends of the same outbox.

`MmsService` writes the MMS to the store after the result, because the companion
is not the default SMS app. It files it as sent first and moves a refused one to
the failed messages after that. So a read holds back the row of an MMS whose
result the companion does not have yet, as it does with one that Android still
writes, and a refused MMS never reads as sent.

`puppetroid.adapter.sms` wraps the four ops for an adapter in Python. `read`
returns a `Batch` of typed `Row`s with the `Cursor` past them, the pair of ids
to store with the rows. `media` reads every piece of a part and returns its
bytes. `follow` subscribes, reads from a cursor, and reads again
after each `row` event, so it yields every row once in the order of the reads.
A read that is refused with `not_connected` waits for the `row` event
of the next link and starts from the same cursor, and any other refusal is
raised. `next_rows` is one such step, for an adapter that keeps the cursor in
its own store. Both take the events of the connection, so it subscribes to
nothing else. `send` returns `Executed`, `Failed`, or `Unknown`.
The module imports nothing of a chat, so an adapter that only reads a
verification code uses it alone.

In the companion check on the Android 14 emulator, whose carrier values turn MMS
off, a text of 200 Korean characters left in parts and came back `executed`, and
its row reached the store as sent. With invented carrier values and a test
server as the MMSC, texts on both sides of each threshold left as the rule says,
and Android's own parser read the MMS back as one sent message with the whole
text. On one real phone, a long text left as one MMS. Only that phone was
tried, and another vendor's `MmsService` may give other codes or keep no row.

An SMS in airplane mode, and one while the emulator's modem reported no voice
and data registration, both came back `generic_failure`
with `SecurityException`: Android raised the exception before the radio
could refuse, so the emulator never gave `no_service` or `radio_off`. On a
real phone these codes are not checked yet. In the check `sms`, an SMS sent
to the emulator reached the test adapter through the store 1.1 seconds after
the console sent it. RCS messages never reach the SMS store, see
[the trust boundary](boundary.md).
