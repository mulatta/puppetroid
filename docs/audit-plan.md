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

Root on the host can still reach the adb server and stop the owner. The plan
does not try to stop root. It removes the reasons to bypass the owner, records
everything that goes through it, and makes a bypass a deliberate act that the
records show as a gap.

This plan comes before the SMS chat channel (S6 of
[chat-plan.md](chat-plan.md)) so that the first SMS a host sends is already
audited, and before any MCP adapter.

## What is not recorded today

| Path | Through the owner | Recorded |
| --- | --- | --- |
| A socket op: tap, text, reply, act, `sms.send`, screen read | Yes | No |
| A lease | Yes | Its start and end only |
| Reconcile: install, grant, revoke, a setting | Yes | The count of findings only |
| The companion link | Yes | Up and closed only |
| Root on the host using the adb server's socket | No | No |
| A call over Bluetooth to the phone (planned) | No | No |

## Order

| ID | Repository | Change | Depends on |
| --- | --- | --- | --- |
| A1 | puppetroid | The metadata record for socket ops, leases, the link, reconcile | |
| A2 | puppetroid | Record every adb command at one chokepoint | A1 |
| A3 | puppetroid | `puppetroid audit`, and `ref` from the chat core | A1 |
| A4 | puppetroid | Maintenance ops for the CLI | A1 |
| A5 | puppetroid | Check whether an app can pose as the companion | |
| A6 | dots | The hash key, a log query, and the rule | A1 |

A1 and A5 branch from trunk. A2, A3 and A4 wait for A1 and do not wait for one
another. A6 waits for A1's option. Then S6 and S7 of the chat plan follow.

| ID | Files |
| --- | --- |
| A1 | `src/puppetroid/audit.py` (new), `socket.py`, `owner.py`, `companion.py`, `reconcile.py`, `config.py`, `nix/module.nix`, `tests/`, `docs/design.md` |
| A2 | `src/puppetroid/adb.py`, `src/puppetroid/audit.py`, `tests/`, `docs/design.md` |
| A3 | `src/puppetroid/audit.py`, `src/puppetroid/cli.py`, `src/puppetroid/adapter/`, `tests/`, `docs/design.md`, `docs/chat.md` |
| A4 | `src/puppetroid/socket.py`, `src/puppetroid/cli.py`, `tests/`, `docs/design.md` |
| A5 | `companion/`, `src/puppetroid/companion.py`, `wire/`, `nix/`, `tests/`, `docs/boundary.md` |
| A6 | dots `machines/pint/`, `clanServices/monitoring/` or `machines/cask/modules/grafana/` |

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
  Which argument of which op is private is a table in `audit.py`, and a test
  fails when an op has no row.
- `ref` is an optional string the caller puts in its request, up to 128
  characters, recorded as given. The chat core sends `outbox:<item id>` with a
  reply, so a record leads to the reply's text and chat in the adapter's
  store.
- `result` is the outcome or the error. `ms` is the time the op took.

Record kinds: `op` (a socket request and its answer), `lease` (opened,
ended and why), `link` (up, closed and why), `run` (a reconcile run's start and
end with its findings), `adb` (one adb command the owner ran, from A2),
`maintenance` (a CLI op from A4).

## A1: the metadata record

- [ ] Depends on: nothing.
- [ ] Builds: `audit.py` with the record, the private-argument table, the
      keyed hash, the hash chain, and two sinks: journald, one JSON record in
      `MESSAGE` with `SYSLOG_IDENTIFIER=puppetroid-audit`, because the hosts'
      fluent-bit filter forwards `MESSAGE` and drops other fields; and the
      file `/var/lib/puppetroid/audit/metadata-YYYY-MM.jsonl`, written with
      fsync per record. Files older than three months are deleted at the first
      write of a month. The socket, the lease, the link and reconcile emit
      records.
- [ ] Builds: option `puppetroid.audit.hashKeyFile`, a credential; the module
      loads it like the other credentials.
- [ ] Result: each socket op, granted or refused, leaves exactly one record.
- [ ] Unit: a record per op kind; a refused op is recorded with its error;
      private values never appear in either sink (a test greps the sinks for
      the hand-made number and text); a new op without a row in the table
      fails a test; the chain verifies, and a removed line breaks it; the
      month rollover deletes only files older than three months; the id
      continues after a restart.
- [ ] Live: the x86 `notifications` and `lease` VM checks also assert that
      `journalctl -t puppetroid-audit` holds one record per op they ran and
      that the chain verifies.
- [ ] Perf: the notification latency p95 of the `notifications` check on
      trunk first, then with the audit; more than 10 % slower fails.

## A2: record every adb command

Every command the owner runs on a phone goes through `adb.py`. A2 records each
one as an `adb` record with the command and its exit status, and the `op` or
`run` record it belongs to. A credential that reaches a command, such as a
Wi-Fi passphrase, is a private value.

- [ ] Depends on: A1.
- [ ] Result: a reconcile run that grants a permission leaves an `adb` record
      that names the package and the permission.
- [ ] Unit: each `adb.py` entry point records once; a Wi-Fi passphrase in a
      command shows only as a hash.
- [ ] Live: the `lease` VM check finds the `adb` records of its run.
- [ ] Perf: none beyond A1.

## A3: `puppetroid audit`, and `ref` from the chat core

- [ ] Depends on: A1.
- [ ] Builds: every socket request accepts the optional `ref`, which A1
      records; `puppetroid.adapter` passes it; the chat core sends
      `outbox:<id>` with each reply and `sms.send`.
- [ ] Builds: `puppetroid audit` lists the host's records by time, peer,
      device, op and result, verifies the chain across the months kept, and,
      given a number or a text on standard input, computes its keyed hash on
      the host and lists the records that name it.
- [ ] Result: from a record of a reply, the operator finds the reply's text
      and chat in the adapter's store with the adapter's CLI.
- [ ] Unit: a reply through the chat core is recorded with its outbox id;
      `puppetroid audit` finds a record by a number; a broken chain is
      reported with the first bad id.
- [ ] Live: in a VM, a reply through the test adapter is found by
      `puppetroid audit` and its `ref` names the outbox item that holds it.
- [ ] Perf: none beyond A1.

## A4: maintenance ops for the CLI

The ops leave out a shell command on purpose, for adapters. A4 adds one for
the CLI only, so that an operator, or an agent working for one, never needs
the adb server's socket.

- [ ] Depends on: A1.
- [ ] Builds: `phone.shell` with `device` and `argv`, accepted only from a
      CLI peer (root or the owner's user) and refused to every adapter. Its
      record is a `maintenance` record with the whole command; the command is
      not private, because a person typed it. `puppetroid phone <device>
      shell -- <argv>` calls it.
- [ ] Builds: the same rule for the screen relay of a handoff when it lands:
      its start and end are records.
- [ ] Result: `settings get`, `dumpsys`, `getprop` and `settings put` run
      through the CLI and show in the audit.
- [ ] Unit: an adapter gets a refusal; a CLI peer gets the output and exit
      status; the record holds the command.
- [ ] Live: in a VM, `puppetroid phone <device> shell -- getprop
      ro.build.version.sdk` answers and leaves a `maintenance` record.
- [ ] Perf: none.

## A5: can an app pose as the companion

The companion connects to an abstract socket on the phone that adb reverses to
the owner. Any app on the phone may connect to an abstract socket. If the owner
accepts the first `hello` that arrives, an app could feed it false
notifications or take replies.

- [ ] Depends on: nothing.
- [ ] Prototype first, on the emulator: a test app connects to the reversed
      socket and says `hello`. Record what the owner does.
- [ ] If the owner accepts it: the owner proves the companion's identity, for
      example by checking the connecting uid on the phone side before the
      reverse hands the connection over, or by a secret that only `adb
      install` and the owner know. The choice is made from the prototype and
      written into `docs/boundary.md`.
- [ ] Unit and live: the posing app is refused in the emulator check; the
      real companion still links.

## A6: dots

- [ ] Depends on: A1.
- [ ] A clan vars generator `puppetroid-audit` on pint makes the hash key, a
      secret deployed to pint for `puppetroid.audit.hashKeyFile`.
- [ ] A saved VictoriaLogs query, or a Grafana panel, over
      `syslog_identifier:puppetroid-audit` with `unpack_json`.
- [ ] The rule that an agent on pint uses `puppetroid phone … shell` and not
      the adb server: a line in the operator's instructions, proposed to the
      operator, not edited by the agent.
- [ ] Live, after the operator deploys pint: the records appear in
      VictoriaLogs; `puppetroid audit` on pint verifies the chain.

## Then: SMS

S6 and S7 of [chat-plan.md](chat-plan.md) follow A1 to A4, with these changes
from the discussion:

- A chat is the other party's number in E.164, not the SMS store's
  `thread_id`, which changes when a thread is deleted and does not exist
  before the first message. A chat with several numbers uses the sorted
  numbers joined.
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
- A call over Bluetooth does not go through the owner. Whether it stays an
  exception with its own record, or gets an owner-side design, is not decided.
- Which client reads SMS is not decided. Hermes's plugin knows only
  KakaoTalk.
- The `dynamic-adapter-user` branch is held: no adapter needs it yet.
