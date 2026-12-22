# Plan: chats over notifications and SMS

At the end, one host runs two chat adapters on one phone. The KakaoTalk
adapter reads conversation notifications and answers through their reply
action, as it does now, but on puppetroid's shared chat core instead of its own
copy. An SMS adapter reads the phone's SMS store and sends through Android's
SMS manager. Both open the same HTTP API to their clients, and neither knows
the other.

The shared core is renamed from `conversation` to `chat`, because Android
already names conversation notifications, and the core must not depend on
them. Notifications and SMS each get a library that knows nothing of chats,
so that an adapter that is not a chat, such as one that records a bank's
notifications, uses them without the chat core. A chat channel for each sits
on top of its library.

```text
3  adapters      puppetroid-kakaotalk   puppetroid-sms   a non-chat adapter
                 (a parser)             (no app code)        │
2  chat          chat.notification      chat.sms             │
                       │                    │                │
1  libraries     adapter.notifications  adapter.sms ─────────┤
                       │                    │          adapter.calls
                       └─────────┬──────────┴────────────────┘
0  socket                adapter.Connection
```

A layer never imports a layer above it. `adapter.notifications`,
`adapter.sms` and `adapter.calls` do not import one another. The chat core
imports none of them: only its channels do.

Calls and screen scripts have their own plans, [call-plan.md](call-plan.md)
and [control-plan.md](control-plan.md). The MCP adapters are a later plan. S1
to S7 leave the owner's existing ops and the conversation API's wire format
unchanged; S8 to S10 then change the API so that a client and the operator can
look up what the store holds, not only follow it.

## Order

| ID | Repository | Change | Depends on |
| --- | --- | --- | --- |
| S1 | puppetroid | Rename the conversation core to `chat` | |
| S2 | puppetroid | Split notifications into `adapter.notifications` and `chat.notification` | S1 |
| S3 | puppetroid-adapters | Build KakaoTalk on the chat core | S2 |
| S4 | dots | Run the thin KakaoTalk adapter on pint | S3 |
| S5 | puppetroid | SMS ops in the companion and the owner, and `adapter.sms` | |
| S6 | puppetroid | The SMS chat channel and `puppetroid-sms` | S2, S5, A1–A4 |
| S7 | dots | Run the SMS adapter on pint | S4, S6 |
| S8 | puppetroid | Look up messages; sends move to `/v1/outbox`; CLI `messages`, `watch` and `send` | S6 |
| S9 | puppetroid-adapters | Hermes sends through `/v1/outbox` | S8 |
| S10 | dots | Lock S8 and S9 together on pint and citra | S9 |

S1, S2 and S5 branch from trunk. S5 waits for nothing and runs beside S1 to
S4. S3 is the `thin-kakaotalk` branch rebuilt on S2; that branch has diverged
from the adapters' main and is rebased, not merged. S4, S7 and S10 change dots and
are deployed by the operator. S8 removes the old send path, so S9 and S10
follow it before either lock moves on its own.

Files each may touch:

| ID | Files |
| --- | --- |
| S1 | `src/puppetroid/adapter/conversation/` → `chat/`, `tests/adapter/conversation/` → `chat/`, `nix/checks/vm/chat.nix`, `nix/modules/default.nix`, `nix/modules/chat.nix`, `nix/checks/module-eval.nix`, `nix/packages/adapter.nix`, `nix/packages/puppetroid.nix`, `flake.nix`, `docs/conversation.md` → `docs/chat.md`, `docs/design.md` |
| S2 | `src/puppetroid/adapter/notifications.py`, `src/puppetroid/adapter/chat/`, `tests/adapter/`, `docs/chat.md`, `docs/design.md` |
| S3 | the adapters' `kakaotalk/`, `nix/`, `hermes/` only if a test needs it, `flake.lock` |
| S4 | dots `machines/pint/modules/puppetroid.nix`, `flake.lock` |
| S5 | `android/companion/`, `contract/companion.json`, `src/puppetroid/owner.py`, `socket.py`, `config.py`, `model.py`, `src/puppetroid/adapter/sms.py`, `nix/modules/default.nix`, `tests/`, `docs/design.md` |
| S6 | `src/puppetroid/adapter/chat/sms.py`, `tests/adapter/chat/`, `nix/packages/sms.nix`, `nix/`, `docs/chat.md` |
| S7 | dots `machines/pint/modules/puppetroid.nix`, `machines/citra/` if a client is added |
| S8 | `src/puppetroid/adapter/chat/`, `tests/adapter/chat/`, `nix/` checks of the chat API, `docs/chat.md` |
| S9 | the adapters' `hermes/`, `nix/module-test.nix`, `flake.lock` |
| S10 | dots `flake.lock` |

## S1: rename the conversation core to `chat`

- [x] Depends on: nothing.
- [x] Edits: the files listed above. No behavior change.
- [x] Builds: `puppetroid.adapter.chat`, `adapters.<n>.chat.*` options, the
      flake check `chat` in place of `conversation`. The old option path gets
      `mkRenamedOptionModule`, so dots keeps evaluating until S4.
- [ ] Result: a grep for `conversation` in `src/` and `nix/` finds only
      Android's own term in `chat.notification` docs.
- [x] Unit: the adapter suite and the root suite pass unchanged apart from
      imports; ruff and ty pass.
- [ ] Live: the x86 `chat` VM test passes; pint's toplevel built from dots
      with puppetroid overridden to this branch evaluates with a rename
      warning and no other diff in `nix-diff` than the store paths of the
      package.
- [ ] Perf: none, the code does not change.

## S2: split notifications into `adapter.notifications` and `chat.notification`

`puppetroid.adapter.notifications` is the layer 1 library. It knows nothing of
chats:

- It subscribes, reconnects, and keeps the owner's `session` and `seq`.
- It runs the receive loop that acknowledges an event only after the caller
  stored it.
- It turns `posted`, `removed` and loss events into typed values.
- It reads what puppetroid defines in an event: the reply target, the
  actions, and the offered media. `reply_target` and `offered_file` move here
  from the conversation core.
- It wraps `notifications.reply`, `notifications.act` and
  `notifications.media`.

The code comes out of the core's `service.py` and `notification.py`, which
hold it today.

The core keeps chats, messages, senders, the allowlist, aliases, clients, the
outbox, the API and the CLI. It reads and sends through a channel. The
`Channel` protocol that S2 built is described in
[chat.md](chat.md#channels).

`chat.notification` is the layer 2 glue on top of the library. It takes what
ties notifications to chats:

- The cursor table, which stores the library's `session` and `seq` with the
  messages.
- The reply target in `chats.reply_session`, `reply_key` and `reply_action`,
  moved into a `notification_targets` table that the channel owns.
- `no_reply_target`, `session_ended`, the requeue on `NotSent`, and forgetting
  a target when its notification is removed. Waiting for a reply target is a
  `retry` the channel returns, so the outbox has no state that only a
  notification channel uses.
- The `App` with `parse`, `kind` and `truncated`.
- The account check, because it reads the account from the parser.

- [x] Depends on: S1.
- [x] Edits: `src/puppetroid/adapter/chat/`, its tests, `docs/chat.md`.
- [x] Builds: `adapter.notifications`, the `Channel` protocol,
      `chat.notification`, and a store
      upgrade that moves the reply target columns into the channel's table
      without losing a target.
- [x] Result: `chat/` outside `notification.py` imports nothing that names a
      notification, a session or a reply target, and `adapter.notifications`
      imports nothing from `chat`. A test fails if either does.
- [x] Unit: the existing service, outbox, API, store and CLI tests pass with
      the test app's parser; a new store test upgrades a v10 file with reply
      targets and finds them in the new table; the outbox model in
      `spec/outbox.qnt` is checked against the renamed states if any state
      changes, and none should.
- [ ] Live: the x86 `chat` VM test with the test app: a notification arrives,
      a reply runs, a removal forgets the target, a reply after the companion
      restarts requeues.
- [ ] Perf: `performance` and `stream_performance` on trunk first,
      then on the branch. A slowdown above 10 % in either fails the PR.

## S3: build KakaoTalk on the chat core

- [ ] Depends on: S2 merged, the adapters' lock on it.
- [ ] Edits: the adapters' `kakaotalk/` down to the parser, `kind`,
      `truncated` and the entry point, `nix/`, `flake.lock`.
- [ ] Builds: `thin-kakaotalk` rebuilt on the adapters' main and on S2.
- [ ] Result: the KakaoTalk package holds no store, outbox, API or CLI of its
      own.
- [ ] Unit: the parser tests and `test_app` pass; the Hermes plugin's tests
      pass against the new adapter's API, with named events.
- [ ] Live: a copy of pint's KakaoTalk store, made on pint and never moved
      off it, opens under the new adapter: the store upgrades from the thick
      adapter's version, the chat count, message count, allowlist and aliases
      match before and after, compared as counts only. The x86 `module-vm`
      check passes.
- [ ] Perf: ingest of the parser test fixtures on the thick adapter first,
      then on the thin one; a slowdown above 10 % fails.

The thick adapter's store format must be one the core can upgrade. If it is
not, S3 adds the upgrade to the core in S2's place and says so.

## S4: run the thin KakaoTalk adapter on pint

- [ ] Depends on: S3 merged.
- [ ] Edits: dots `flake.lock`, the option rename in
      `machines/pint/modules/puppetroid.nix`.
- [ ] Builds: pint and citra toplevels.
- [ ] Result: the deployed adapter is the thin one, and its API sends named
      events, `409` on a reused key, and outbox items.
- [ ] Live, after the operator deploys pint and citra together: the adapter's
      store upgraded with the same counts as before; Hermes's connection is
      up; a direct message to the owner's chat reaches Hermes and its answer
      arrives in KakaoTalk, which the operator confirms.
- [ ] Perf: none beyond S3.

This PR changes how a live interaction runs and waits for the operator's
review before merge.

## S5: SMS ops in the companion and the owner

The companion gains `READ_SMS`, `RECEIVE_SMS` and `SEND_SMS` in its manifest.
The owner grants them only on a device whose declaration, or an adapter's
`requires`, sets `sms = true`, and revokes them otherwise. Installs through
`adb install` already exempt the restricted SMS permissions.

| Op | Parameters | Result |
| --- | --- | --- |
| `sms.read` | `after`: `{"sms": id, "mms": id}`, `limit` | The rows after each id, oldest first, each with `table`, `id`, `thread_id`, `address`, `date`, `type` (inbox or sent), `body`, and for MMS the text parts and the media parts as [media of a message](design.md#media-of-a-message) |
| `sms.subscribe` | none | An event each time the companion sees a new row, carrying only `table` and `id`, so the adapter reads it with `sms.read` |
| `sms.send` | `address`, `text` | `outcome`: `executed` when the radio accepted every part, `failed` with `no_service`, `radio_off`, `generic_failure` or `null_pdu`, `unknown` when no result came within 60 seconds |

Long text goes out as a multipart SMS. Sending MMS is not part of S5. Since
then a long text leaves as an MMS where the carrier asks for one, see
[SMS ops](design.md#sms-ops).

`puppetroid.adapter.sms` is the layer 1 library over these ops, the
counterpart of `adapter.notifications`: typed rows, a read loop that resumes
from a pair of ids, and `send`. It knows nothing of chats, so an adapter that
only reads a verification code uses it alone.

- [x] Depends on: nothing.
- [x] Edits: the files listed above, and `contract/companion.json` for the new
      link messages.
- [x] Builds: the three ops, the device option `sms`, the owner's check that
      only adapters that require `sms` may call them, and `adapter.sms`.
- [x] Result: an adapter without `requires.sms` gets the error
      `adapter '<name>' requires no sms` from every SMS op.
- [x] Unit: fakecompanion tests for each op and each send outcome; the contract
      checks on both sides; a module eval test that `sms = false` revokes;
      `adapter.sms` against a fake owner, and a test that it imports nothing
      from `chat`.
- [ ] Live on pint's phone, with the operator's approval for the send:
      `sms.read` returns rows, shown as counts per table and type only;
      `sms.subscribe` fires when the operator sends one SMS to the phone;
      `sms.send` to the operator's own number returns `executed`, and the
      sent row appears in the next `sms.read`; a 200-character Korean text
      arrives as one message or as parts, which is recorded as the carrier's
      behaviour.
- [ ] Perf: `sms.read` of 1000 rows under 2 seconds on the phone, measured
      on trunk's nearest op first.

## S6: the SMS chat channel and `puppetroid-sms`

`chat.sms` is layer 2 glue on `adapter.sms`. A chat is the other party's
number in E.164. The companion reads one address of an MMS, so a group MMS
lands in the chat of its sender or of its first recipient. A sender key is the
number. A message ID is `sms:<id>` or `mms:<id>`. The channel's cursor is the
pair of last ids, kept in its own table. A number that never wrote can be
allowed with `chats allow` before the first send. The channel backfills the
store from the oldest row on first start, so nothing that the phone keeps is
lost while the adapter was down. S6 waits for A1 to A4 of
[audit-plan.md](audit-plan.md), so that its sends are audited from the first.

- [x] Depends on: S2 and S5.
- [x] Edits: `chat/sms.py`, its tests, `nix/packages/sms.nix` for a
      `puppetroid-sms` output, `docs/chat.md`.
- [x] Builds: the channel and the entry point. The adapter has no app code,
      so it lives in this repository.
- [x] Result: `puppetroid-sms` serves the same API as the KakaoTalk adapter.
- [x] Unit: the channel against fakecompanion: backfill, a new row, a send
      that is `executed`, `failed` and `unknown`, a restart that resumes from
      the cursor without duplicates.
- [ ] Live on pint's phone: the adapter backfills, counts match `sms.read`;
      a client sends to the operator's number with approval and the message
      arrives; an SMS from the operator arrives on the event stream.
- [ ] Perf: backfill of the phone's whole store, timed; ingest of a new row
      until it is on the stream, under 2 seconds.

## S7: run the SMS adapter on pint

- [ ] Depends on: S4 and S6.
- [ ] Edits: dots `machines/pint/modules/puppetroid.nix` (the adapter, its
      `requires.sms`, its clients), and a client on citra if Hermes uses it.
- [ ] Builds: pint and citra toplevels.
- [ ] Live, after the operator deploys: the adapter is up, its allowlist
      admits only the chats the operator chose, and one round trip works.

This PR changes a live interaction and waits for the operator's review.

## S8: look up messages, and one shape for sends and the stream

Before S8 the API served one client, which followed the store: the only read
was `GET /v1/events`, everything after a `seq`. A client could not ask for a
chat's last messages, and the operator's CLI showed none on purpose.
`/v1/messages` named the send queue, not the messages, so the messages had no
resource of their own. S8 makes the API what it would have been with lookups
from the first day.

| Use | Request | Answer |
| --- | --- | --- |
| Look up | `GET /v1/messages?chat=&sender=&since=&until=&q=&limit=&cursor=` | `{"messages": [...], "next": <cursor or null>}`, newest first, with a `Feed-Position` header |
| Send | `POST /v1/outbox` with `{chat_id, text, client_key}`, as today | 202 and the item `{id, chat_id, client_key, state, reason}`; the same `client_key` gives the same item |
| Follow a send | `GET /v1/outbox/<id>` | `queued`, `sending`, `executed`, `failed` or `unknown` |
| Follow the store | `GET /v1/events?after=<seq>&chat=&sender=` | server-sent `message` and `item` events, as today |
| Chats and files | `GET /v1/chats`, `/v1/chats/<id>`, `/v1/files/<id>` | unchanged |

Decisions:

- **Two orders, two cursors.** The stream is in the order messages reached
  the store (`seq`), so a backfilled old message is not missed. A lookup is in
  the order they were written (`time_ms`, then `seq`), behind a cursor the
  client does not read. Neither order serves the other's use.
- **A lookup tells where the stream stands.** `Feed-Position` is the last
  `seq` when the lookup ran. A client reads the history and opens the stream
  `after` that position, with no gap and no duplicate.
- **One message shape.** A lookup and a `message` event carry the same JSON.
- **One query in the store.** `Store.find(scope, Query) -> Page` serves the
  API, the CLI and a later MCP adapter. A client's scope is its allowed chats
  and senders. The operator's scope is every chat: the allowlist bounds what a
  client may see, and the operator owns the phone.
- **Text search.** `q` uses an FTS5 table with the trigram tokenizer. A query
  shorter than three characters, such as a two-syllable Korean word, falls back
  to a scan inside the other filters.
- **Each lookup is logged.** The adapter writes one journal line per lookup:
  who, which chats, how many messages. Not the text, and not `q`.
- **`executed` means the phone's app took the send.** It does not mean the
  other party received it. The sent message then appears as `sender: "me"`.
- **The operator may send.** `send` goes through the outbox like a client's
  reply, so its audit record carries `ref: outbox:<id>`. The service sends
  it, so the record's peer is the adapter, and the item's client `@cli`
  tells that the operator queued it.

CLI, the same for every chat adapter:

- `messages [--chat C] [--sender K] [--since T] [--until T] [-q TEXT] [--limit N] [--json]`
- `watch [--chat C] [--sender K] [--json]`, which follows the stream
- `send --chat C TEXT`, or the text on standard input

- [x] Depends on: S6.
- [x] Builds: the outbox at `/v1/outbox`; `POST /v1/messages` and
      `GET /v1/messages/<id>` removed in the same change.
- [x] Builds: `GET /v1/messages`, `Feed-Position`, and the stream's `chat`
      and `sender` filters, all over `Store.find`.
- [x] Builds: the FTS5 table, filled for the messages the store already holds.
- [x] Builds: CLI `messages`, `watch` and `send`.
- [x] Unit: a client sees only its chats and senders in a lookup and in the
      stream; the operator sees all; history then stream from `Feed-Position`
      gives every message once; a cursor walks a chat whose messages arrived
      out of order; `q` finds a two- and a three-character Korean word; a
      lookup's journal line has no text; `send` from the CLI is audited with
      its outbox item.
- [x] Perf: a lookup with and without `q` on a store the size of pint's,
      timed. It was timed on a made-up store of 100,000 messages, with
      `tests/adapter/chat/lookup_performance.py`, and on no real store.

## S9: Hermes sends through `/v1/outbox`

- [ ] Depends on: S8.
- [ ] Edits: the adapters' Hermes client and `nix/module-test.nix`, and the
      lock of puppetroid.
- [ ] Unit and VM: the client's send and its state, through the new path.

This PR is pushed with the operator's approval.

## S10: lock S8 and S9 together

- [ ] Depends on: S9.
- [ ] Edits: dots `flake.lock`, both inputs in one commit.
- [ ] Live, after the operator deploys: Hermes's reply reaches KakaoTalk; the
      operator's `messages` lists the chat it answered.

## Open

- A group MMS lands in the chat of one number. `sms.send` takes one address,
  also for a text that leaves as an MMS.
- `rcs_user_setting = 0` keeps Chat+ off on pint's phone. RCS messages never
  reach the SMS store, so Chat+ must stay off for S6 to see every message.
- Two long Korean replies from pint's phone arrived in pieces and out of
  order. That suggests that its carrier does not join a multipart SMS. The
  companion now sends such a text as an MMS when the carrier's values ask for it, see
  [SMS ops](design.md#sms-ops). Whether that MMS arrives as one message is not
  checked on the phone yet.
- Whether an outbox item can name the message its send became. The phone
  would have to report the sent message's ID; S8 leaves the item without it.
