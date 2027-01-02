# Write a program that talks on calls

`Line` is the Python client of [the call service](call-service.md). Your program waits
for a call or places one, sends and receives audio, and hangs up. `Line` keeps to
[the contract of the API](../reference/calls-api.md): it follows the events, opens the
WebSocket again after a break, sends a request again when no reply came, and ends a call
that your program leaves.

It is the module `puppetroid.call_client.line` in `src/`. It needs Python 3.12 and
`aiohttp` 3.12, or later versions. It needs nothing else of puppetroid, so a program
can also copy the directory `src/puppetroid/call_client`. Before you start, you need
the address of a running service and [a token](call-service.md) from its operator.

## Run the example

[`calls-line.py`](calls-line.py) answers each call, plays a tone of 10 seconds, stops the
tone when the other party speaks, and hangs up:

```sh
export PYTHONPATH=src CALLS_URL=http://10.0.0.1:7443 CALLS_TOKEN=<token>
python3 docs/guide/calls-line.py
```

With a number, it places a call instead:

```sh
python3 docs/guide/calls-line.py '+82 10 0000 0001'
```

A test runs it against the service.

## Get a call

Open one `Line` and keep it open for as long as your program runs. Each way to a call is
an `async with` block. You hold the call from its first line on. When you do not get the
call, for example because the caller gave up, `NotHeld` comes instead. Catch it for each
call, or the first such call ends your program:

```python
async def answers(ring: Ring) -> None:
    try:
        async with ring.answer() as call:
            await talk(call)
    except NotHeld as failed:
        print("not held", failed.over)
```

This program has one call at a time. While it talks, the loop over `line.rings()` stands
still:

```python
async with Line(url, token) as line:
    async for ring in line.rings():
        await answers(ring)
```

To notice other calls while you talk, give each call a task of its own:

```python
async with Line(url, token) as line, asyncio.TaskGroup() as calls:
    async for ring in line.rings():
        calls.create_task(answers(ring))
```

An exception that leaves one task of the group cancels the others and ends their calls. So
catch in `answers` what `talk` may raise.

| What you want | Write |
| --- | --- |
| Wait for calls that ring and that nobody holds | `async for ring in line.rings()` |
| Know at each change which calls ring and have no holder | `async for rings in line.ringing()` |
| Answer one | `async with ring.answer() as call` |
| Turn one away | `await ring.decline()` |
| Place a call | `async with line.dial(number) as call` |
| Wait for calls that another client or program has | `async for other in line.elsewhere()` |
| Take one of them over | `async with other.take() as call` |

- To leave the block ends the call. That holds for `break`, for an exception, and for a
  task that is cancelled, also while you still wait for the call. Nothing else is ended:
  when another program took the call, it keeps the call.
- The `over` of `NotHeld` says [why](#know-why-a-call-is-over) you did not get the call.
- `rings` and `elsewhere` raise `NotServed` when the service answers the event stream with
  401, because it does not know your token. `Line` does not ask again. After any other
  status it does, so a wrong path shows only in
  [what an operator sees](#what-an-operator-sees).
- `Line(url, token)` raises `ValueError` when `url` has no `http://` or `https://`, or no
  host.
- While the service cannot be reached, the loops and the blocks wait, and `Line` tries
  again every half second. `line.contact` tells such a wait from a time without calls.
- Take a call only when a person or a new reason asks for it. `elsewhere` also names the
  calls of other programs with your token. It does not name a call that this `Line` had
  before, so two programs do not take one call from each other without end.

## Hear and speak

`call.audio` gives one `Audio` each time the audio of the call begins:

```python
async for audio in call.audio:
    async for samples in audio:
        ...
```

The inner loop ends when the audio breaks. `Line` then opens it again, and the outer loop
gives the next `Audio`. The outer loop ends when the audio is gone for good, and
`call.over` then says why.

| | What it does |
| --- | --- |
| `audio.rate` | The samples a second, in both directions. Read it from each `Audio` |
| `audio.seconds_left` | The seconds after which the service hangs up, as of the start of this `Audio` |
| `audio.resumed` | You got an earlier `Audio` of this call, and it broke. What the other party said in between is lost, and so is what you had sent and had not left |
| `audio.hold` | The value of the hold that this audio belongs to. Keep it out of your logs |
| `audio.dropped` | How many frames were dropped because your program did not read. `Line` keeps the newest 2500 |
| `await audio.send(samples)` | Sends signed 16-bit little-endian samples of one channel. `False` says that this `Audio` broke |
| `left = await audio.mark()` | Sends a mark and returns at once, before the audio has left |
| `await left` | Waits for that mark. `True` says that all audio before it has left for the phone or was cleared, and `False` that the audio broke before |
| `await audio.clear()` | Drops the audio that has not left for the phone. A `send` that still waits in another task sends no more of its samples and returns `True` |

- Send at most 50 seconds ahead. The service closes the audio of a program that sends
  more.
- A mark says that the audio left for the phone. The other party hears it about half a
  second later. After `clear`, the marks before it are `True` too, so a mark alone does not
  say that a sentence was played.
- `if await audio.mark():` raises `TypeError`, because the mark is not its result. Write
  `if await left:`.
- After an `Audio` with `resumed`, send again what the other party still has to hear.
- `Line` notices a dead connection about 3 seconds after the last frame and opens the
  next one half a second later. The service gives a call without audio 5 seconds.
- No frame comes while the call is on hold or before the other party picks up. `Line` then
  sends a ping every 2 seconds, and opens a new connection when a reply takes longer than
  1 second.
- The inner loop first gives every frame that came before the audio broke, also when your
  program reads them later. So a slow reader can get up to 2500 frames of a call that is
  over or that another program has by now. Look at `call.over` before you answer to them.

## Hang up

`await call.end()` hangs up and returns why the call is over. Only `Ended` says that the
call ended, and `Ended("owner")` [does not say it of the
phone](#know-why-a-call-is-over). After `Lost`, another program may have it. After
`Refused`, the service did not take the end. `call.end()` does not wait for audio that you
sent before. To say a last sentence, send it, send a mark, wait for the mark and half a
second more, and then end the call, as `speak` in the example does.

When you cancel `call.end()`, the end still goes on. When you leave the block without it,
`Line` ends the call in the background, so the call can go on for a moment after the block.
When you close the `Line`, it takes at most 5 seconds to end what is left.

## Place a call once

`line.dial(number)` places one call. The block starts as soon as the service shows the
call, which is before the other party picks up. The first `Audio` comes with the pickup.

When your program may crash and place the same call again, make up a key, write it down
beside the number first, and pass both with `line.dial(number, key)`. The service places
one call for a key. With the key of an earlier dial you get the call of that dial, and
`NotHeld` when that call is over.

- A key belongs to one number. With another number you get
  `NotHeld(Refused(409, "idempotency_conflict"))`, and the call of the key goes on
  untouched.
- With a key of your own, the block starts only when the service has answered the dial,
  because only that answer says that the key belongs to the number. Without a key, the
  first event that shows the call is enough. So when the other party picks up while the
  answer is late, they hear nothing until it comes, and the service hangs up after
  5 seconds. Pass a key only when you need it.
- One `Line` uses a key for one block at a time. A second one raises `ValueError`.
- When you leave the block before the call shows, `Line` looks for the call for a minute.
  After that it remembers the key for as long as it is open, for the newest 100 such
  dials. It ends the call as soon as the call shows. A `Line` that you closed ends
  no call that comes later.

## Hand a call over

A stored key is right only when the program that had the call is dead. The new program
then goes on with the same hold. While both run, the audio of the newer one replaces that
of the older one, and an end that the older one has already sent cuts the newer one off.

A program that is alive hands its call over in another way. The new program takes the call,
and the old one gets `Lost("taken")`:

```python
async for other in line.elsewhere():
    if other.id == wanted:
        async with other.take() as call:
            await talk(call)
```

After `Lost("replaced")` or `Lost("taken")`, the old program ends nothing any more. It also
gets no call with the key again.

## What an operator sees

`Line` writes to the Python logger `puppetroid.call_client.exchange` when its connection to
the service changes, and when the audio of a call cannot be opened. No line has a token, a number, a key or a hold.

| Level | Line |
| --- | --- |
| `INFO` | `connected to 10.0.0.1:7443`, and after an outage also since when and how many tries failed |
| `WARNING` | `no connection to 10.0.0.1:7443: status 503`, once for each outage |
| `WARNING` | `no audio of c7 from 10.0.0.1:7443: status 503`, or `no reply` in place of the status. It comes for the first request of a call that failed, and `c7` is the `id` of the call |
| `ERROR` | `10.0.0.1:7443 refuses this client: status 401`. `Line` does not ask again |

`line.contact` tells your program the same: `state` is `connecting`, `connected`, `lost` or
`refused`, `since` is the time of the last change, `why` is the newest reason, and
`failures` counts the tries of this outage. A connection that dies without a sign counts as
connected for up to 20 seconds.

## Know why a call is over

`call.over`, the result of `call.end()` and `NotHeld.over` have one of these values:

| Value | What happened |
| --- | --- |
| `Ended(why)` | The call is over. `why` is one of [the reasons of the contract](../reference/calls-api.md#values-of-why), and `client` when a program ended it |
| `Ended("owner")` | The service lost the program that owns the phone, or stopped, and lets the call go. It does not know whether the phone ended the call, also when you had asked for the end. A connected call can go on for up to 30 seconds more, and until then a new dial can get `busy`. A call that still rings comes from `line.rings()` again |
| `Lost("taken")` | Another client or program took the call. The other party is still connected to it |
| `Lost("answered")` | Another client or program answered first |
| `Lost("released")` | The hold is over and nobody took the call, for example because the phone did not take an answer |
| `Lost("replaced")` | Another program goes on with your hold, because it [used your key](#hand-a-call-over) |
| `Lost("restarted")` | The service started again. It ends a call that was connected. One that still rings comes from `line.rings()` again |
| `Lost("withdrawn")` | The operator took the number from the clients while nobody held the call |
| `Lost("gone")` | The service does not know the call any more, nor how it ended |
| `Lost("closed")` | Your program closed the `Line` before the call was over |
| `Refused(status, error)` | The service refused the request, with [an error of the contract](../reference/calls-api.md#errors). `error` is `None` when the refusal named none |
| `NotPlaced(reason)` | The phone placed no call. You may dial again |
| `Unsure()` | Nobody knows whether the phone placed the call. Do not dial again without a person or a new reason, because the other party's phone may ring twice. When the call shows, the service or `Line` ends it, unless it became the call of a newer dial to the same number |

A refusal of the phone while the call still rings does not reach your program. `Line`
answers again until the call stops ringing or another client has it.
