# Plan: an audit of every phone operation

At the end, every operation on a phone goes through the owner, and the owner
records each one. A record says who did what to which phone, when, with which
result, and which item of the caller's own store it concerns. It names a
number and a text only by a keyed hash. It goes to journald, from where the
hosts' log stack ships it to VictoriaLogs on another host, and to a file on
the phone's host that keeps three months and chains each record to the one
before it.

A record holds no message text and no number. This follows how audit logs are
usually kept and the boundary of the hosts: the log stack is read by everyone
in the monitoring group, and the hosts' rule keeps private values out of logs.
What was sent where stays in the system of record, the adapter's store, which
only root and the adapter's user read; a record points into it with `ref`.
VictoriaLogs takes inserts only, so a record that reached it cannot be removed
from the phone's host.

```text
 adapter ─┐                          ┌─▶ journald ─▶ fluent-bit ─▶ VictoriaLogs (30 days, insert only)
 CLI ─────┴─▶ owner.sock ─▶ owner ───┴─▶ audit file (3 months, hash chain)
                              │
                              ▼
                     one adb chokepoint ─▶ phone
```

Root on the host can reach the adb server, stop the owner and rewrite the
audit file, and no program on the host can stop it. The plan does not take
root away: deploying a NixOS host needs it, and the host deploys like every
other. It moves each everyday task that needed root to a path through the
owner, narrows who can become root to the one key that deploys, and makes
each use of root an event the log stack reports. See [Root on the host](#root-on-the-host).

This plan comes before the SMS chat channel (S6 of
[chat-plan.md](chat-plan.md)) so that the first SMS a host sends is already
audited, and before any MCP adapter.

## What is not recorded today

The owner records each socket op, lease, reconcile run and adb command, the
companion link, and each call that rings, is answered or ends. A7 stopped
apps on the phone from closing the companion link. These paths are still
not recorded:

| Path | Through the owner | Recorded |
| --- | --- | --- |
| Root on the host using the adb server's socket | No | No |
| Another computer the phone trusts for USB or wireless debugging | No | No |
| The audio of a call over Bluetooth, planned in [call-plan.md](call-plan.md) | Planned, once K4b of that plan lands | Planned, once K4b of that plan lands |

## Order

| ID | Repository | Change | Depends on |
| --- | --- | --- | --- |
| A1 | puppetroid | The metadata record for socket ops, leases, the link, reconcile | |
| A2 | puppetroid | Record every adb command at one chokepoint | A1 |
| A3 | puppetroid | `puppetroid audit verify` and `find`, and `ref` from the chat core | A1 |
| A4 | puppetroid | Maintenance ops and operators for the CLI | A1 |
| A5 | puppetroid | Check whether an app can pose as the companion | |
| A6 | dots | The hash key, a log query, alerts, and the rule | A1 |
| A7 | puppetroid | A companion link no app on the phone can close | A5 |
| A8 | puppetroid | Refuse writes while the audit file cannot be written | A1 |
| H2 | dots | Narrow root on the phone's host to the deploy key | A4, A6 |

A1 and A5 branch from trunk. A2, A3, A4 and A7 wait for A1 or A5 and do not
wait for one another. A6 waits for A1's option. H2 waits for A4, so that the
operator has every tool before losing sudo, and comes last, because a mistake
in it locks the operator out. S6 and S7 of the chat plan follow A1 to A4 and
do not wait for A7 or H2. A8 waits for A1 only.

| ID | Files |
| --- | --- |
| A1 | `src/puppetroid/audit.py` (new), `socket.py`, `owner.py`, `companion.py`, `reconcile.py`, `config.py`, `nix/modules/default.nix`, `tests/`, `docs/design.md` |
| A2 | `src/puppetroid/adb.py`, `src/puppetroid/audit.py`, `tests/`, `docs/design.md` |
| A3 | `src/puppetroid/audit.py`, `src/puppetroid/cli.py`, `src/puppetroid/adapter/`, `tests/`, `docs/design.md`, `docs/chat.md` |
| A4 | `src/puppetroid/socket.py`, `src/puppetroid/peer.py`, `src/puppetroid/cli.py`, `nix/modules/default.nix`, `nix/modules/chat.nix`, `tests/`, `docs/design.md` |
| A5 | `android/companion/`, `src/puppetroid/companion.py`, `contract/`, `nix/`, `tests/`, `docs/boundary.md` |
| A6 | dots `machines/pint/`, `clanServices/monitoring/` or `machines/cask/modules/grafana/` |
| A7 | `android/companion/`, `src/puppetroid/companion.py`, `contract/`, `tests/`, `docs/boundary.md` |
| A8 | `src/puppetroid/audit.py`, `src/puppetroid/socket.py`, `src/puppetroid/owner.py`, `tests/`, a VM check, `docs/design.md` |
| H2 | dots `machines/pint/`, `nixosModules/users.nix` |

## The record

```text
{"id": 1042, "time": 1797750116.653, "prev": "sha256:…", "peer": "adapter:sms",
 "device": "phone", "op": "sms.send", "args": {"address": "h:a3f9…", "text": "h:77c1…", "text_len": 42},
 "ref": "outbox:57", "result": "executed", "ms": 812}
```

- `id` counts up across restarts; the owner reads the last id from the
  metadata file when it starts.
- `prev` is the hash of the previous record's line, so a removed or changed
  line breaks the chain.
- `peer` is `adapter:<name>` or `cli:<uid>`.
- `args` keeps what is not private as it is, and replaces each private value
  by `h:` and a keyed hash. The key is a host secret, so the same number has
  the same hash on one host and no list of numbers can be hashed to find it.
  Which argument of which op is private is the audit rule of that argument
  in `contract/owner.json`, and a test fails when an op has no entry.
- `ref` is an optional string the caller puts in its request, up to 128
  characters, recorded as given. The chat core sends `outbox:<item id>` with a
  reply, so a record leads to the reply's text and chat in the adapter's
  store.
- `result` is the outcome or the error. `ms` is the time the op took.

Record kinds: `op` (a socket request and its answer), `lease` (opened,
ended and why), `link` (up, closed and why), `run` (a reconcile run's start and
end with its findings), `adb` (one adb command the owner ran, or the
count of its repeats, from A2),
`maintenance` (a CLI op from A4), `call` (a call that rings, is answered or
ends, from K1 of [call-plan.md](call-plan.md)).

## A1: the metadata record

- [x] Depends on: nothing.
- [x] Builds: `audit.py` with the record, the private-argument table, the
      keyed hash, the hash chain, and two sinks: journald, one JSON record in
      `MESSAGE` with `SYSLOG_IDENTIFIER=puppetroid-audit`, because the hosts'
      fluent-bit filter forwards `MESSAGE` and drops other fields; and the
      file `/var/lib/puppetroid/audit/metadata-YYYY-MM.jsonl`, written with
      fsync per record. Files older than three months are deleted at the first
      write of a month. The socket, the lease, the link and reconcile emit
      records.
- [x] Builds: option `puppetroid.audit.hashKeyFile`, a credential; the module
      loads it like the other credentials.
- [x] Result: each socket op, granted or refused, leaves exactly one record.
- [x] Unit: a record per op kind; a refused op is recorded with its error;
      private values never appear in either sink (a test greps the sinks for
      the hand-made number and text); a new op without a row in the table
      fails a test; the chain verifies, and a removed line breaks it; the
      month rollover deletes only files older than three months; the id
      continues after a restart.
- [x] Live: the x86 `notifications` and `lease` VM checks also assert that
      `journalctl -t puppetroid-audit` holds one record per op they ran and
      that the chain verifies.
- [ ] Perf: the notification latency p95 of the `notifications` check on
      trunk first, then with the audit; more than 10 % slower fails.

## A2: record every adb command

Every command the owner runs on a phone goes through `adb.py`. A2 records each
one as an `adb` record with the command and its exit status, and the `op` or
`run` record it belongs to. A credential that reaches a command, such as a
Wi-Fi passphrase, is a private value.
Every command is in the audit, but a command that repeats under the same
parent with the same status, such as the panel check every 10 seconds, adds
to a count on one record instead of a record each time.

- [x] Depends on: A1.
- [x] Result: a reconcile run that grants a permission leaves an `adb` record
      that names the package and the permission.
- [x] Unit: each `adb.py` entry point records once; a Wi-Fi passphrase in a
      command shows only as a hash.
- [x] Unit: 1,000 panel checks leave at most four records whose counts sum
      to 1,000 of each command; a changed status is written at once; the
      hourly and the stop flush write the count; ids and the chain stay
      continuous; the commands of an op are never counted.
- [x] Live: the `lease` VM check finds the `adb` records of its run.
- [x] Perf: none beyond A1.

## A3: `puppetroid audit`, and `ref` from the chat core

The log stack already lists and filters records, so the command does only what
the log stack cannot: check the chain, and find a number or a text, which needs
the hash key that only the host holds.

- [x] Depends on: A1.
- [x] Builds: every socket request accepts the optional `ref`, which A1
      records; `puppetroid.adapter` passes it; the chat core sends
      `outbox:<id>` with each reply and `sms.send`.
- [x] Builds: `puppetroid audit verify` checks the chain across the months
      kept and names the first bad id. `puppetroid audit find` reads a number
      or a text on standard input, computes its keyed hash on the host, and
      prints the records that name it. Both run for root and for an
      operator (A4).
- [x] Result: from a record of a reply, the operator finds the reply's text
      and chat in the adapter's store with the adapter's CLI.
- [x] Unit: a reply through the chat core is recorded with its outbox id;
      `puppetroid audit` finds a record by a number; a broken chain is
      reported with the first bad id; the months that the retention deleted
      are no break; an adapter cannot call the ops; the value given to
      `find` reaches neither sink.
- [x] Live: in a VM, a reply through the test adapter is found by
      `puppetroid audit find` with its text, and its `ref` names the outbox
      item that holds it. A reply names no chat ID, so the chat ID finds
      nothing. See [Open](#open).
- [x] Perf: none beyond A1.

## A4: maintenance ops and operators for the CLI

The ops leave out a shell command on purpose, for adapters. A4 adds one for
the CLI only, so that an operator, or an agent working for one, never needs
the adb server's socket. It also lets a named user be a CLI peer, so that the
operator does this without root.

- [x] Depends on: A1.
- [x] Builds: option `puppetroid.operators`, a list of users. The module puts
      them in a group that may connect to the owner's socket, and the owner
      counts a peer in that group as a CLI peer, recorded as `cli:<uid>`.
- [x] Builds: an operator runs each adapter's CLI, such as `chats list`,
      without root. Whether through the adapter's socket or a group that may
      read its store is decided from a prototype and written into
      `docs/design.md`.
- [x] Builds: `device.shell` with `device`, `argv` and an optional `stdin`,
      accepted only from a CLI peer and refused to every adapter. Its record
      is a `maintenance` record with the whole command and its `stdin`; the
      command is not private, because a person typed it. Its output is not
      recorded. `puppetroid shell [<device>] -- <argv>` calls it.
- [ ] Builds: the same rule for the screen relay of a handoff when it lands:
      its start and end are records.
- [x] Result: `settings get`, `dumpsys`, `getprop` and `settings put` run
      through the CLI and show in the audit.
- [x] Unit: an adapter gets a refusal; a CLI peer gets the output and exit
      status; the record holds the command; a user in the operators group is a
      CLI peer and a user outside it is refused.
- [x] Live: in a VM, an operator who is not root runs `puppetroid shell
      -- getprop ro.build.version.sdk`, `puppetroid audit
      verify` and an adapter's `chats list`; the first leaves a `maintenance`
      record.
- [x] Perf: none.

## A5: can an app pose as the companion

The companion connects to an abstract socket on the phone that adb reverses to
the owner. Any app on the phone may connect to an abstract socket. If the owner
accepts the first `hello` that arrives, an app could feed it false
notifications or take replies.

- [x] Depends on: nothing.
- [x] Prototype first, on the emulator: a test app connects to the reversed
      socket and says `hello`. Record what the owner does.
- [x] If the owner accepts it: the owner proves the companion's identity, for
      example by checking the connecting uid on the phone side before the
      reverse hands the connection over, or by a secret that only `adb
      install` and the owner know. The choice is made from the prototype and
      written into `docs/boundary.md`.
- [x] Unit and live: the posing app is refused in the emulator check; the
      real companion still links.

## A6: dots

- [x] Depends on: A1.
- [x] A clan vars generator `puppetroid-audit` on pint makes the hash key, a
      secret deployed to pint for `puppetroid.audit.hashKeyFile`.
- [x] A saved VictoriaLogs query, or a Grafana panel, over
      `syslog_identifier:puppetroid-audit` and the owner's unit, with
      `unpack_json`. Any process on the host may write to journald under that
      identifier, so the query also matches the unit; which field fluent-bit
      keeps for it is checked first.
- [x] Alerts: no record from the owner while it should be running, or a gap
      in the ids. Root logins and sudo on the phone's host are listed on the
      dashboard from the journal, not alerted on: root logs in on every
      deploy, so an alert said nothing.
- [x] The phone declares wireless debugging off
      (`global.adb_wifi_enabled = "0"`), so reconcile reports and reverts it.
- [ ] The rule that an agent on pint uses `puppetroid shell` and not
      the adb server: a line in the operator's instructions, proposed to the
      operator, not edited by the agent.
- [ ] Live, after the operator deploys pint: the records appear in
      VictoriaLogs; `puppetroid audit verify` on pint verifies the chain.

## A7: a companion link no app can close

A5 showed that an app on the phone can connect to the companion's abstract
socket first. It cannot take the link, but it can hold it closed. Once, the
owner also took more than two minutes to see a dead link.

- [x] Depends on: A5.
- [x] Builds: the owner picks a random socket name for each link and sends it
      to the companion in the broadcast only `DUMP` holders receive, so no app
      knows the name before the companion connects.
- [x] Builds: a heartbeat on the link, so either side sees a dead link in
      seconds. The cause of the two minutes is found first; if a read that
      does not end on close is the cause, it is fixed there.
- [x] Unit and live: the posing app of A5 can no longer close the link; a link
      killed on the phone is seen as closed within the heartbeat period.

## A8: refuse writes while the audit file cannot be written

The design says that the owner writes each record before it answers, so an
answer that a caller saw always has its record. Before A8 the code did not
hold to that when the file failed. `Audit._write` in
`src/puppetroid/audit.py` caught an `OSError` from each sink, logged it and
went on, so on a full disk the owner kept sending SMS and tapping the screen
with no record in the file.

The operator decided the rule:

- While the month's file `metadata-YYYY-MM.jsonl` cannot be written, the
  owner refuses each new request for an op that takes the write turn or
  acts on a channel. Reads stay open.
- journald stays best effort. The owner does not wait for it, as before,
  and a record that journald drops refuses nothing.
- An op that already runs cannot be undone. It runs to its end, and only
  new requests are refused.
- The owner's status shows the audit as unavailable.

The plan reads the two kinds of op from the contract:

| Refused while the file fails | Op |
| --- | --- |
| Takes the write turn | `lease.open`, `device.reconcile`, `device.shell` |
| Writes inside a lease | `app.start`, `input.tap`, `input.text`, `input.key`, `input.swipe` |
| Acts on a channel | `notifications.reply`, `notifications.act`, `sms.send`, `call.answer`, `call.end`, the ops that L2 of [claim-plan.md](claim-plan.md) gives `claim` |

Every other op stays open, `screen.read`, `screen.wait` and `lease.close`
among them, so a lease that was open can still read and give the turn back.

The state starts when a write to the file fails and ends at the next
record that the file takes. The owner needs no probe for that. The state
matters only to a request, and every request writes a record, a refused
one included, so the record of the first request after the disk has room
again ends it. That request is still answered by the state it met.

A record that the file could not take is missing from it. The ids go on in
the owner, so `puppetroid audit verify` names the first record after the
state as the place where the chain breaks, and the journal copy holds the
records in between when journald took them.

- [x] Depends on: A1.
- [x] Builds: `Audit` tells the file's sink from journald's. A failure of
      the file sets the state, with the error, and the next record that
      the file takes clears it. A failure of journald is logged as today.
      The owner logs one line when the state starts and one when it ends,
      not one per record.
- [x] Builds: the gate refuses the ops of the table while the state holds,
      with the error `audit unavailable: <the error of the file>`, before
      the op takes the turn or sends anything to the phone. The refusal
      writes its record as any refusal does.
- [x] Builds: each device's `status.json` holds `"audit": "unavailable"`
      and the error while the state holds, and loses the field when it
      ends. `status.json` is the owner's status until the `status` op of
      the design's [open decisions](design.md#open-decisions) lands.
- [x] Edits: `docs/design.md`, [The audit](design.md#the-audit). The
      sentence that a record which cannot be written to one place is still
      written to the other becomes this rule.
- [x] Unit: the test makes the file fail with a real `OSError`. It creates
      a directory where the month's file goes, before the `Ledger`'s first
      write, so `os.open` fails with `EISDIR`. Then:
  - `sms.send`, `lease.open` and `device.shell` get the error, and the fake
    companion and the fake phone receive nothing.
  - `sms.read`, `notifications.subscribe`, `screen.read` inside a lease
    opened before the failure, `lease.close` and `audit.verify` answer.
  - `status.json` shows the audit as unavailable.
  - The test removes the directory. The next request, a read, writes its
    record to the file, and the request after it, `sms.send`, runs.
    `status.json` no longer names the audit.

  The directory takes the place of the next month's file, and the test's
  clock moves into that month, so the lease is opened before the failure.
  `tests/test_audit_file.py` holds these tests.
- [x] Unit: a journald sink that raises `OSError` on every record refuses
      nothing.
- [x] Unit: an op that the gate admitted before the file failed runs to its
      end and answers.
- [x] Live, in a VM check: the machine mounts a tmpfs of 1 MiB at
      `/var/lib/puppetroid/audit` from boot. The test fills it with a file
      of zeros until the write fails with `ENOSPC`. The test adapter's
      `notifications.reply` and the CLI's `puppetroid shell -- true` get the
      error, the test app's log holds no reply, and the device's
      `status.json` shows the audit as unavailable. The test deletes the
      file of zeros. Passes when the next reply is `executed`,
      `status.json` no longer names the audit, and `puppetroid audit
      verify` names the first record after the state as the break.
      It is the last subtest of the `notifications` check. `audit verify`
      names the first id that the file missed and says that the ids up to
      the first record after the state are missing.
      Right after the disk is full, the test reloads the owner, so the
      records of a reconcile meet the full disk first, and then it waits on
      `status.json` alone. The test driver runs each command under
      `set -euo pipefail`, and `audit verify` exits 1 once the file has
      missed a record, so the verify cannot sit in that wait.
- [x] Perf: none. The gate reads one field.

## Root on the host

| Task that needs root today | Without root |
| --- | --- |
| Looking at the phone (`settings`, `dumpsys`) | `puppetroid shell` as an operator (A4) |
| Checking and searching the audit | `puppetroid audit verify` and `find` as an operator (A3) |
| Reading an adapter's store | the adapter's CLI as an operator (A4) |
| Stopping, starting and restarting an adapter, `account reset` | `systemctl` and the adapter's CLI as an operator, allowed by a polkit rule |
| Reading the logs | the `systemd-journal` group, or the log stack |
| Deploying, rolling back | root, with the one deploy key (H2) |
| Anything else | root, with the same key, or the console |

## H2: narrow root to the deploy key

H1, a deploy through a signed system without remote root, was dropped: it
would make the phone's host deploy unlike every other host for little gain,
since root still deploys it. H2 removes what made root easy to reach.

- [ ] Depends on: A4 and A6, and a console login tried by hand first.
- [ ] Builds: only the operator's hardware-backed key logs in as root, and as
      the operator's account; no key of a host that runs agents does. The
      operator's account leaves `wheel`, so it has no sudo, and joins
      `puppetroid.operators` and `systemd-journal`.
- [ ] Result: a deploy works as before; the operator looks at the phone,
      restarts an adapter and reads the audit and the logs without root; each
      root login is in the journal and on the dashboard.
- [ ] One-time, by hand on the phone: revoke the USB debugging
      authorizations and accept only the host's key again, so no other
      computer the phone once trusted reaches it.

What is left: whoever holds the deploy key, and someone at the console or
holding the phone. The deploy key asks for no touch, so any program running as
the operator on the operator's machine, an agent included, can log in as root
with it; requiring a touch would make every deploy wait for one, and the
operator chose not to. An agent logs in as the operator's account and never as
root. Each root login is in the journal, shipped to the log stack, where an
audit finds a root login outside a deploy.

## Then: SMS

S6 and S7 of [chat-plan.md](chat-plan.md) follow A1 to A4, with these changes
from the discussion:

- A chat is the other party's number in E.164, not the SMS store's
  `thread_id`, which changes when a thread is deleted and does not exist
  before the first message. A group MMS lands in the chat of one number,
  because the companion reads one address of an MMS.
- A number that never wrote can be allowed with `chats allow` before the
  first send.
- The live steps run one at a time with the operator: counts after the
  backfill; an SMS from the operator's phone reaches the stream in two
  seconds; a send to the operator's own number, approved first; a 200
  character Korean text, whose arrival the operator reports; a restart without
  duplicates; a send in airplane mode, to record the real failure reason.

## Open

- Message text and numbers stay in the adapters' stores and on citra in
  clear, readable by root. Encrypting those stores, or a sealed field in the
  record for values that no store keeps, such as text typed on the screen,
  is not part of this plan; such text is recorded by hash and length.
- The KakaoTalk store on pint is not backed up.
- A Hermes warning logged one KakaoTalk chat ID; keeping IDs out of Hermes's
  logs is separate work.
- A call goes through the owner and is recorded since K1 of
  [call-plan.md](call-plan.md), and its record counts the bytes of audio since
  K4a. The audio over Bluetooth waits for K4b of that plan.
- Which client reads SMS is not decided. Hermes's plugin knows only
  KakaoTalk.
- The `dynamic-adapter-user` branch is held: no adapter needs it yet.
- A8 covers requests only. Whether the periodic reconcile run and the
  return to `idleScreen`, which the owner starts on its own, also wait
  while the audit file cannot be written is not decided.
- A reply through a notification is recorded with the notification's `key`
  and its text, and `ref` names the outbox item, but no field names the chat.
  `puppetroid audit find` with a chat ID therefore finds no reply. A request
  field that the owner records as a keyed hash, such as the chat ID, would
  close that. It is not decided.
