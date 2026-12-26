# Plan: calls answered by an agent

At the end, a call to the operator's own number that the operator does not
answer, or declines, is forwarded by the carrier to this phone's number, and
an agent answers it. Another client of the operator can take the call over
while the other party stays on the line. The phone uses its own SIM and its own
number. No SIP account and no VoIP number takes part.

Every part of a call goes through the owner. An adapter sees a ringing call
with its number, answers it and ends it through ops, and the owner sends each
op to the companion over USB. The audio of the call crosses a Bluetooth
hands-free link between the phone and the host. This plan calls that link the
audio link. The owner holds the audio link, declares it and audits it. An
adapter gets the audio from the owner and never opens the audio link or a
Bluetooth socket. The owner sends no operation over the audio link.

```text
 caller ─▶ carrier ─▶ the operator's number, unanswered or declined
                         └─ forwarded ─▶ this phone's SIM

                                      ┌─ USB ─▶ companion, default dialer:
 call service  ─▶ owner.sock ─▶ owner ┤          see, answer, end
   call.* ops, and the audio          └─ helper ◀─ Bluetooth ─▶ phone:
                                                 audio both ways. No
                                                 call operation
```

The audit holds, for each call, its start and end, its duration, the other
party's number as a keyed hash, the adapter that took it, and how many bytes
of audio went each way. A request that the call service sends for a client names
that client as `client:<name>`. The audit never holds the audio.

K0, K1 and K4a are built, and K2 is built and deployed with three live checks
left. K3 is closed. Its first call carried the audio both ways over Bluetooth, see
[What the first call showed](../design/call-trials.md#what-the-first-call-showed). K4b is designed in
[The audio link](../design/audio-link.md). Its units U1 to U6 are built and checked in VMs.
U7, on the real phone, has begun: calls were answered there through the audio
link, and the operator heard them. Its boxes below are not ticked off yet.

[The audit](../design/audit.md#the-audit) records every op, so the first call an agent
answers is already audited. The adapter is [the call service](../guide/call-service.md), with its
own user and its own `requires`. The agent is a client of its API and holds no
lease.

## Order

| ID | Repository | Change | Depends on | Real phone, with approval |
| --- | --- | --- | --- | --- |
| K0 | puppetroid | Rule 2 of `docs/design/boundary.md` | | No |
| K1 | puppetroid | Call ops through the companion, with the dialer role | | No. The emulator |
| K2 | dots | The host's Bluetooth on NixOS, without the phone | K0 | No. The operator deploys the host |
| K3 | dots, removed after | The prototype on an existing stack. Closed after its first call | K1, K2 | Yes, every row |
| K4a | puppetroid | `call.audio` in the owner, against a fake audio link | K1 | No |
| K4b | puppetroid | The helper, the bond and the module | K4a, and the first call of K3 | Yes, for U7 |
| K5 | puppetroid | The call service, in [the plan for the call API](call-api.md) | K4b | Yes |
| K6 | puppetroid | Taking a call over from another client | [The kinds of numbers](call-api.md#k5-the-kinds-of-numbers) of K5 | No. K9 of [the plan for the call API](call-api.md#k9-the-clients-side) tries it |

K0 and K1 branch from trunk and do not wait for each other. K2 waits for K0,
so that the host turns a radio on only after the boundary allows it. K3 needs
K2's host, and K1 for the rows in which the companion answers and ends a
call. Its other rows start once K2 is deployed, with a person who answers on
the phone's screen. K2 changes dots, and the operator deploys it.

## K2: the live checks that are left

- [ ] Live: the controller shows the same address after two reboots.
- [ ] Live: the SCO routing is read back from the chip, if the chip answers
      such a read. It needs a raw HCI socket, so root. If the chip does not
      answer, K2 says so, and P1 of K3 is the only evidence.
- [ ] Live: with the controller powered, the phone still reaches the
      network through the access point, and the owner still reaches the
      phone over USB.

## K4b: U7, on the real phone

U7 is on the real phone, with approval.

- [ ] U7: the owner makes the bond through the vendor's screens, and the contact
      and message access of the host is off after it.
- [ ] U7: the operator calls the phone from another phone. A test adapter answers
      and plays a tone, which the operator hears. What the operator says is
      checked as byte counts only.
- [ ] U7: P9 and P10 of K3 again, on the product's stack. A call that a person
      answers on the phone has its audio on the phone, and so have one that a person
      dials and one that he takes in an app during a held call.
- [ ] U7, look at what the companion reports on this build: in a phone call alone, and
      when a second call rings, no call of an app. After an app's call, the end of it
      within a second, and the held call off hold.
- [ ] U7, measure: the time from `call.answer` to audio, how long the phone rings
      before the carrier gives up, and the time that the host's controller needs to
      start. They set the limit of an answer. The SCO routing of the host's chip is
      checked after a second start of the controller too.
- [ ] U7, measure: the frames lost over an hour, which decides whether BlueALSA
      stays. The access point and adb are in use during the call.
- [ ] U7: P8 of K3 on the product's stack. After a restart of the phone, of the
      host, and of BlueZ, and after the phone was out of range, the link is ready again
      by itself. Measure the time until it is.
- [ ] U7, measure: a day without calls. Whether the phone or its power saving drops the
      link, how soon it is back, and what the link costs the battery.
- [ ] U7, measure: the time that the Bluetooth link alone adds to the audio in each
      direction. The limit of [K5](../design/call-trials.md#k5-the-call-service) is set from
      it.
- [ ] U7, measure: what a forwarded call shows as its number, and whether anything
      marks it as forwarded. The operator sets the carrier's forwarding.

## K5 and K7 to K13: the API, dialing and the clients

These tasks are in [the plan for the call API](call-api.md). The adapter that holds
the claim `calls` serves an API to clients on the network, and the agent is one
of these clients. What the agent says, asks, notes and announces is a matter of its own
settings, and not of this repository. Two plugins for Hermes use the API:
`puppetroid-call` for an agent, and later `puppetroid-asterisk` for a person at a
softphone. The call service records calls, as
[K12](call-api.md#k12-recordings-of-calls) says.

Agents that are built with several SDKs will use this API. They share one contract,
which is written: [`calls-api.json`](../../contract/public/calls-api.json). Every
client sees the calls of every allowed number, and the first to answer gets the call.
[K10](call-api.md#k10-numbers-for-each-client) lets the operator give a number to one
client, and is put off until a second agent comes.

## K6: taking a call over

A client takes over a call that another client holds, and the other party stays on the
line. Only the client that holds the call in [the call service](../guide/call-service.md)
changes. The owner and the phone do not change.

The new client opens `GET /v1/calls/{id}/audio?take=true`. The old one gets the close code
4005 `taken` and does not open its WebSocket again. The owner gives a call one audio
connection, so the service closes the old one before it opens the new one.

- [ ] Depends on: [the kinds of numbers](call-api.md#k5-the-kinds-of-numbers) of K5,
      which changes the same code. It does not wait for K7.
- [ ] First, in `spec/call_service.qnt`: one client at a time hears and speaks, no
      client takes a call without the right to, the late `end` of the old client does
      not end the call of the new one, and each call ends at some time.
- [ ] Builds: `take` of a client in Nix, false by default. Only a client that has it can
      take a call over.
- [ ] Builds: `take=true` for an `active` call that another client holds. The service
      refuses it without the right, for a call that rings, for one that nobody holds, and
      for one that is ending. A call is ending from the moment `end` is sent.
- [ ] Builds: the 5 seconds that a call may be without a WebSocket. Taking the call over
      does not start them anew, and only audio that has opened stops them.
- [ ] Builds: `longestTaken`, a host option for the longest time of a call that was taken
      over. It counts from the first answer, so taking a call again does not add time.
- [ ] Unit: two clients take one call at the same time, the new audio does not open, the
      other party hangs up in between, the owner is lost in between, and the client that
      holds the call takes it.
- [ ] Live, in the VM with a fake phone: two clients take a call from each other ten
      times, and the phone has one call throughout.
- [ ] Measure: the gap in each direction, and the old client's audio that comes after the
      change. The limit is 100 milliseconds for the gap, and no old audio. First measure
      one client that opens its WebSocket again. A run that is all silence and one with
      old audio mixed in both have to fail the check.

## Open

- **The ring signal and the caller's number over Bluetooth.** BlueALSA hands
  them out only over the interface that also dials, so the owner takes neither.
  See [Choices](../design/audio-link.md#choices).
- **The chip's default SCO routing**, and whether the chip answers a read
  of it.
- **Whether the vendor's build moves a call to the phone when the link goes**, as
  Android 14 does on the emulator.
- **Whether the phone and the chip are patched** against the published
  attacks on classic Bluetooth's session key.
- **What the dialer role changes for a person at the phone.** The
  companion's call screen, or none, replaces the vendor's. Whether a person
  can still place a call, an emergency call among them, and whether the
  vendor's build gives the role back to its own dialer, are unverified.
- **A second call during a call.** K1 refuses a second answer. Whether the
  second caller hears a busy signal, rings on, or is forwarded again is the
  carrier's behaviour and is unverified.
- **Where a call goes when this phone does not answer**, such as while the
  owner is down. The carrier decides, and what it does is unverified.
- **Which calls were forwarded.** Whether a forwarded call can be told
  from a call to this phone's own number is measured in U7.
- **The gap over real Bluetooth** when a client takes a call over. The check of K6
  runs against a fake phone.
