# Plan: files without the screen

At the end, a chat client gets every file that reaches the phone without the
screen. For each other file it learns that one came and why it is not there.
This plan opens no KakaoTalk chat, downloads nothing from one, and sends no
file. See [the roadmap](roadmap.md) for its place among the other plans.

## Decisions

The operator made these two.

- **No screen for now.** Files use only the paths that need no screen.
- **Several photos of one message come later.** Until then the client learns
  how many there were.

## What reaches the client without the screen

| File | Path | Client gets |
| --- | --- | --- |
| One photo in KakaoTalk | The notification's media | The file, as today |
| Attachments of an MMS | The companion reads the part from the SMS store | Each picture. One failed entry with the name for any other attachment |
| Several photos in KakaoTalk | Not in the notification | One failed entry for each photo |
| A video in KakaoTalk | Not in the notification | One failed entry |
| A plain file in KakaoTalk | Only its name is in the notification | One failed entry with the name |

A chat client cannot send a file without the screen. KakaoTalk's reply action
takes no file, and `sms.send` takes only text. The API therefore gets no upload
and no `files` in the outbox in this plan.

## The message's files

`file` of a message becomes `files`, a list. It is empty for a message without
a file, and it is never null.

```json
"files": [
  {"state": "ready", "id": 41, "name": null, "mime": "image/jpeg", "size": 1024},
  {"state": "failed", "id": 42, "name": "report.pdf", "mime": null, "size": null, "reason": "not_carried"}
]
```

| Field | Content |
| --- | --- |
| `state` | `ready` or `failed`. A client treats a state that it does not know as not ready, so that a later state for a download in progress breaks no client |
| `id` | The file's own number. `GET /v1/files/<id>` returns a ready one. Today the ID is the message's `seq`, which names one file at most |
| `name` | The name that the sender's app gave, or null. It is data from a stranger, never a path |
| `mime`, `size` | As today. Both can be null in a failed entry |
| `reason` | Only in a failed entry. The reasons of today, and `not_carried`: the message said that a file came, and the channel did not bring it |

The order of the list is the order of the message.

## Tasks

| ID | Repository | Change | Depends on | Operator's approval |
| --- | --- | --- | --- | --- |
| F1 | puppetroid-adapters | Hermes reads `files`, and `file` from an older adapter | | Merge |
| F2 | puppetroid | `files` in the store, the API and the contract | | |
| F3 | puppetroid | `sms.media`, and the attachments of an MMS in `files` | F2 | |
| F4 | puppetroid-adapters | KakaoTalk names the files that a notification does not carry | F2 | Merge |
| F5 | the host's configuration | Lock F1, F3 and F4, and deploy | F1, F3, F4 | Deploy |
| F6 | puppetroid-adapters | Hermes stops reading `file` | F5 | Merge |

Hermes is deployed before the phone's host, so at no time does an adapter send
a list that Hermes cannot read.

Files each task may touch:

| ID | Files |
| --- | --- |
| F1, F6 | `hermes/chat/client.py`, `hermes/chat/adapter.py`, their tests |
| F2 | `src/puppetroid/adapter/chat/`, `contract/chat-api.json`, `docs/chat.md`, tests, `nix/checks/vm/chat.nix` |
| F3 | `android/companion/`, `contract/companion.json`, `contract/owner.json`, `src/puppetroid/companion.py`, `src/puppetroid/socket.py`, `src/puppetroid/adapter/sms.py`, `src/puppetroid/adapter/chat/sms.py`, `docs/design.md`, `docs/chat.md`, tests, `nix/checks/vm/sms.nix` |
| F4 | `kakaotalk/src/`, its tests, `kakaotalk/docs/design.md`, `flake.lock` |
| F5 | the host's `flake.lock` |

F3 edits `src/puppetroid/socket.py`, as G0 and G2 of
[access-plan.md](access-plan.md) do. The one that lands later rebases.

## F1: Hermes reads the list

- [ ] Builds: the client parses `files`. When a message has `file` and no
      `files`, it reads that as a list of one.
- [ ] Builds: Hermes gets every ready picture of a message, and one line for
      each file that is missing, with its name when there is one.
- [ ] Unit: two pictures, a ready and a failed file, an unknown state, an empty
      list, and the old `file`.
- [ ] Live: a real Hermes gateway against the adapter's API with the tests'
      stub model receives a message with two pictures.
- [ ] Performance: the time from the event to the model's request for one
      picture. Measure trunk first. Fail above twice trunk.

## F2: the list in the API

- [x] Builds: `files` as [above](#the-messages-files) in the store, the event
      stream, `/v1/messages` and the contract. `file` goes away.
- [x] Builds: a store upgrade that gives each kept file an ID of its own. No
      message and no file is lost.
- [x] Builds: the reason `not_carried`, and `Parsed` with a list of files for
      each message.
- [x] Unit: an upgrade from the present store with a ready, a failed and an
      evicted file. A client gets no file of a chat that is not its own.
- [x] Live, in the VM: the `chat` check receives one photo and reads the same
      bytes by the file's ID.
- [x] Performance: `/v1/messages` with 500 messages. Measure trunk first. Fail
      above 1.5 times trunk.

An upgraded file keeps its message's `seq` as its ID, because clients fetched
it by that number. A new file gets a higher ID than every older file.

In the `chat` check, the tests' owner takes the place of the phone and the real
owner. The check covers the service, its store and its API. A photo from the
test app to an adapter is what the `notifications` check covers.

`/v1/messages` with 500 messages took 4.4 ms without files and 6.4 ms with one
file for each message, against 4.0 ms and 5.3 ms before the change. Each is the
median of 5 runs of 60 requests, on one machine, in turns with trunk.

## F3: attachments of an MMS

- [x] First: prove in the VM that the companion, which is not the default SMS
      app, can open `content://mms/part/<id>` with `READ_SMS`. When it cannot,
      stop and report.
- [x] Builds: `sms.media` with `part` and `offset`. It returns a piece in the
      form of `notifications.media`, for the role `sms`. It changes nothing on
      the phone and needs no claim.
- [x] Builds: `chat.sms` reads the parts of an MMS of an allowed chat only,
      within the limits for files, and lists all of them. Each has its name.
- [x] Builds: a new version of the companion's link.
- [x] Unit: a part of a row that the adapter may not read, a part that is gone,
      a part over the limit, and a link that closes between two pieces.
- [x] Live, in the VM: an MMS with two pictures reaches the API as two ready
      files with the same bytes.
- [ ] Performance: the time to read a part of 1 MiB. Measure
      `notifications.media` for the same size first. Fail above 1.5 times that.

The companion opens a part with `READ_SMS` alone. The provider of the SMS store
declares no other permission for a read, and the emulator's default SMS app was
another app when the check `companion` read the same bytes.

An attachment that is no picture keeps the rule of the core. The client gets a
failed entry with the reason `unsupported_type`, the MIME type and the name.

The last box is open, because `notifications.media` alone is no like
comparison. It serves bytes that the owner already holds, and `sms.media`
fetches them from the phone when it is asked. In the VM, with 12 reads of
1 MiB for each, in turns, in each of 2 runs:

| Time | Median of each run | Range |
| --- | --- | --- |
| `notifications.media`, from the first call to the last byte | 11 and 14 ms | 8 to 36 ms |
| `sms.media`, from the first call to the last byte | 109 and 117 ms | 78 to 146 ms |
| A picture, from its post to the last byte of `notifications.media` | 282 and 295 ms | 272 to 377 ms |

`sms.media` is over the limit against the first row and under it against the
third. A part of 4096 bytes took 15 and 17 ms, so the 6 calls for 1 MiB cost
the time and not its bytes. The companion spends about 10 ms of each call on
the provider, which it asks for the part's row and for the file.

## F4: what KakaoTalk did not carry

- [ ] Builds: the parser turns `사진 N장을 보냈습니다.` into N entries,
      `동영상을 보냈습니다.` into one, and `파일: <name>` into one with its name,
      each `not_carried`. The name is decoded when it is percent-encoded.
- [ ] Builds: the text of the message stays as it came, because a person can
      type the same words. An entry says what the text says and no more.
- [ ] Unit: each phrase, N of 1 and of 30, a name with a line break or a
      slash, and a name whose percent code is broken.
- [ ] Live, on the phone after F5: the operator sends one photo, three photos,
      a video and a PDF, and the client lists one ready file and five failed
      ones.
- [ ] Performance: the parser's existing test stays under its limit.

## F5: deploy

- [ ] Builds: the lock moves to F1, F3 and F4, and both systems build.
- [ ] Live: Hermes is deployed first and still shows a photo from the old
      adapter. The phone's host follows, and the companion's link comes up.
- [ ] Live: the scenario of F4 on the phone, and one MMS with a picture.
- [ ] Performance: none beyond F2 and F3.

## F6: the old field goes

- [ ] Builds: the client reads `files` only.
- [ ] Unit: a message without `files` is refused as a broken answer.
- [ ] Live: a photo reaches Hermes after its next deploy.
- [ ] Performance: none.

## Unproven

- Whether KakaoTalk uses other phrases, such as for a photo with a caption or
  for a phone set to another language. A phrase that the parser does not know
  stays a text, and the client learns of no file.
