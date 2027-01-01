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

The call ops, the audio link, the call service, dialing and taking a call over are
built. [What each step of the calls proved](../design/call-trials.md) has the finished
steps up to the call service, under the names K0 to K5. This plan holds the checks that
are left on the real host and the real phone. Calls were answered there through the
audio link, and the operator heard them. The boxes below are not ticked off yet.
[The plan for the call API](call-api.md) has the tasks of the service and its clients.

## The host's Bluetooth

These checks are left of [K2](../design/call-trials.md#k2-the-hosts-bluetooth-without-the-phone).

- [ ] Live: the controller shows the same address after two reboots.
- [ ] Live: the SCO routing is read back from the chip, if the chip answers
      such a read. It needs a raw HCI socket, so root. If the chip does not
      answer, K2 says so, and the audio of the first call is the only evidence.
- [ ] Live: with the controller powered, the phone still reaches the
      network through the access point, and the owner still reaches the
      phone over USB.

## The audio link on the real phone

The operator approves these checks. Other pages call them U7, the last unit of
[K4b](../design/call-trials.md#k4b-the-helper-and-the-bond). P8 to P10 are rows of
[the prototype's table](../design/call-trials.md#k3-the-prototype-on-the-real-phone).

- [ ] The owner makes the bond through the vendor's screens, and the contact
      and message access of the host is off after it.
- [ ] The operator calls the phone from another phone. A test adapter answers
      and plays a tone, which the operator hears. What the operator says is
      checked as byte counts only.
- [ ] P9 and P10 again, on the product's stack. A call that a person
      answers on the phone has its audio on the phone, and so have one that a person
      dials and one that he takes in an app during a held call.
- [ ] Look at what the companion reports on this build: in a phone call alone, and
      when a second call rings, no call of an app. After an app's call, the end of it
      within a second, and the held call off hold.
- [ ] Measure: the time from `call.answer` to audio, how long the phone rings
      before the carrier gives up, and the time that the host's controller needs to
      start. They set the limit of an answer. The SCO routing of the host's chip is
      checked after a second start of the controller too.
- [ ] Measure: the frames lost over an hour, which decides whether BlueALSA
      stays. The access point and adb are in use during the call.
- [ ] P8 on the product's stack. After a restart of the phone, of the
      host, and of BlueZ, and after the phone was out of range, the link is ready again
      by itself. Measure the time until it is.
- [ ] Measure: a day without calls. Whether the phone or its power saving drops the
      link, how soon it is back, and what the link costs the battery.
- [ ] Measure: the time that the Bluetooth link alone adds to the audio in each
      direction. The limit for [the service](call-api.md#answer-a-call-on-the-real-phone) is
      set from it.
- [ ] Measure: what a forwarded call shows as its number, and whether anything
      marks it as forwarded. The operator sets the carrier's forwarding.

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
- **A second call during a call.** The owner refuses a second answer. Whether the
  second caller hears a busy signal, rings on, or is forwarded again is the
  carrier's behaviour and is unverified.
- **Where a call goes when this phone does not answer**, such as while the
  owner is down. The carrier decides, and what it does is unverified.
- **Which calls were forwarded.** Whether a forwarded call can be told
  from a call to this phone's own number is measured with the audio link.
