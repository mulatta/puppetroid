# Plan: an API for calls

A client on the network answers a call that comes in, places one, or takes over a call
that another client holds. It hears and speaks over a WebSocket. This API is built:

- [Run the call service](../guide/call-service.md) says how a host declares it, with the
  blocked numbers, the calls of strangers, dialing, taking a call over and the
  recordings.
- [The reference](../reference/calls-api.md) lists the routes and the messages.
- [Write a program that talks on calls](../guide/calls-line.md) describes `Line`, the
  client's side in `src/puppetroid/call_client`.
- [How the call service works](../design/call-service.md) has the decisions and their
  reasons.

This plan holds what is left: checks on the real phone, also of the plugin for
[Hermes](https://github.com/NousResearch/hermes-agent) that answers calls, and the
judgment that the API is stable. What an agent says, asks, notes and announces is a
matter of the agent's own settings, and not of this repository. See
[the roadmap](roadmap.md) for the place of this plan among the others.

## Order

| Task | Depends on | Operator |
| --- | --- | --- |
| [Answer a call on the real phone](#answer-a-call-on-the-real-phone) | [The audio link on the real phone](calls.md#the-audio-link-on-the-real-phone) | Approves the test calls |
| [Place a call on the real phone](#place-a-call-on-the-real-phone) | | Approves each test call |
| [Answer calls in Hermes](#answer-calls-in-hermes) | [Answer a call on the real phone](#answer-a-call-on-the-real-phone) | Approves the test calls |
| [Judge whether the API is stable](#judge-whether-the-api-is-stable) | All of the above, and a deployment | Judges the result |
| [Take a call over on a softphone](#take-a-call-over-on-a-softphone). Not designed | The API is stable | |
| [Announcements](#announcements). Put off | Placing a call on the real phone | Approves the test calls |
| [Numbers for each client](#numbers-for-each-client). Put off | A second agent | Says which agent gets which number |

## Answer a call on the real phone

- [ ] Live, on the phone with approval: the operator calls, a test client answers,
      and the operator hears its tone. `clear` stops a long tone.
- [ ] Measure: the time that the service and the owner add to the audio in each
      direction, and the time from `clear` to silence. The limit is set from the time
      that the Bluetooth link alone adds. With stand-ins for the phone and the client,
      the service adds 0.3 milliseconds each way, see
      [What it adds in time](../design/call-service.md#what-it-adds-in-time). The phone's
      host is not measured.

## Place a call on the real phone

[Dialing](../design/calls.md#dialing) is built and checked on the emulator. The
emulator cannot answer these questions.

- [ ] Live, on the phone with approval for each call: a test client dials the
      operator's own second phone and plays a tone. The phone rings, and each side hears
      the other.
- [ ] Live, in the same calls: whether Android reports `active` at the moment at which
      the other party picks up. The emulator reported it before anybody picked up. When
      the real phone does the same, a client needs another way to tell the ringing tone
      from a voice.
- [ ] Live, in the same calls: whether the phone shows the dialed number in the form in
      which the owner sent it. With another form, each dial becomes `unknown` and its
      call ends after 10 seconds.
- [ ] Live, in the same calls: whether the audio comes over Bluetooth before the other
      party picks up.

## Answer calls in Hermes

With [the plugin `puppetroid-call`](../../hermes/call/README.md), an agent in Hermes
places a call that a chat asked for. With its setting `incoming`, it also answers a call,
takes a message, and sends an account of it to one chat. Both are tested with stand-ins for
the voice program and the model.

- [ ] Live, on the phone with approval: the operator calls and leaves a message. The named
      chat gets the account once, and the chat's model starts no turn.
- [ ] Live, in the same calls: how long the phone rings while the program checks the speech
      servers, and how long the caller waits for the first answer of the model.
- [ ] Live, on the phone with approval: the operator calls while a speech server is stopped.
      The phone rings on, and the chat is told once.
- [ ] Live, on the phone with approval: the voice program is stopped while the phone rings.
      After its start, the chat is told of the missed call once.
- [ ] Live, on the phone with approval: Hermes restarts during a call. The caller hears the
      goodbye, and the chat gets the account after the restart.

## Judge whether the API is stable

- [ ] Live: an agent in Hermes answers calls and places them through `puppetroid-call`.
- [ ] Builds: a script that counts from the logs and the audit: the calls, the calls left
      without a client, the numbers dialed twice, each `unknown` with its cause, and the
      calls without sound. It prints no number.
- [ ] Live, on the phone with approval: during a call, the service restarts, USB is lost,
      Bluetooth is lost, or the client ends. The call ends within its limit each time.
- [ ] Live, on the phone with approval: a second client takes a call over, and the other
      party stays on the line. Measure the gap over Bluetooth.
      [The measured gap](../design/call-service.md#the-gap-of-a-take) leaves Bluetooth out.
- [ ] Decides: the operator sets the measure, reads the counts, and says whether the API
      is stable. It gets no new feature until then.

## Take a call over on a softphone

`puppetroid-asterisk` is a second plugin for Hermes. With it, a person takes over on a
softphone a call that an agent holds. It is not designed, and its design does not start
before the API is stable.

- The API gets no new route for it. The events show a call that another client holds,
  and [`take=true`](../guide/call-service.md#taking-a-call-over) takes it over.
- The API is the same with `puppetroid-call` and without it.

## Announcements

This task is put off. It is for a client that places a call with one request and cannot
hold a WebSocket.

- [ ] Builds: `POST /v1/audio`, with a limit on size and length, and the
      conversion to the rate of the call.
- [ ] Builds: a dial that names an uploaded announcement. The service waits for the other
      party, waits for silence for a limited time, plays once, and ends the call.
- [ ] Unit: a call that nobody answers, a call that ends in the middle of the
      announcement, and a repeated request. `played` is true only when the last
      sample has left for the phone.
- [ ] Live, on the phone with approval: the operator's second phone hears the
      whole announcement once.

## Numbers for each client

Today the service shows a call that it serves to every client, and the first
one to answer gets it. With two agents, the operator cannot say which of them answers
a number. This task is put off until a second agent comes. It changes no message of the
API, because a client already sees only the calls that it is served.

- [ ] Builds: `calls allow --client <name> <number>`. Only that client then sees and
      answers the calls of the number. Without `--client`, a number stays open to all
      clients.
- [ ] Unit: a client gets no event for a call of another client's number, and every
      request for that call gets `not_found`.

## Open

- **Recorded menus.** Pressing a key during a call needs one more op. It is not
  planned until a call needs it.
- **Where the softphone's side runs.** When a call that a person took over has
  to last through a restart of Hermes, the program that joins the softphone to the API
  has to run outside Hermes. Not decided.
