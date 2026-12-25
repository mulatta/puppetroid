# Roadmap

This page says what is left and in which order. [The design](../design/overview.md),
[the chat core](../design/chat.md) and [the trust boundary](../design/boundary.md) say what exists.
A plan holds one task for each change, with what it builds and how it is
checked.

| Track | At the end | Tasks |
| --- | --- | --- |
| Chats over MCP | An agent reads the chats that the operator allowed, and sends where the operator lets it | [The plan for chats over MCP](chat-mcp.md), M4 |
| Screen | An agent sees a picture of the screen, and a phone unlocks without its password in the audit | [The tasks of the plan for the screen](screen.md#tasks) |
| Calls | An agent answers the phone, and calls the numbers that the operator allowed | [The plan for calls](calls.md), the live checks of K2, U7 of K4b and K6, and [the plan for the call API](call-api.md), the calls of K5 on the phone and K7 to K10 |

## Order

```text
 MCP      M4
 Calls    U7 of K4b ─▶ K5 on the phone ─▶ K9 ─┬─▶ K7 ─▶ K8
                                              └─▶ K6
```

The calls wait for no other track. The code of K4b and K5 is built, and what is left
of both runs on the real phone. K9 answers incoming calls first. The parts of K9 that
need no phone can start now.

## What waits for the operator

| Task | What the operator does |
| --- | --- |
| M4 | Makes a token for the new client, deploys, and gives the agent its chats |
| U7 of K4b | Deploys the audio link, places the test calls, and sets the carrier's forwarding for one of them |
| K5 | Approves the test calls |
| K6 | Picks how a call goes back to the operator |
| K7 | Reviews before the merge, and approves each test call. K7 lets a client place calls that cost money |
| K8 | Approves the test calls |
| K9 | Decides what the agent may say and agree to, and whether it says that it is an agent |
| KakaoTalk's screen | Decides whether to start |
| Root on the phone's host | Decides, and first tries a login at the console by hand. See [Beside the tracks](#beside-the-tracks) |
| The measures of [the plan for the screen](screen.md#tasks) and of the SMS store | Allows the use of the real phone |

## KakaoTalk's screen

No plan exists yet, and it needs the operator's word first. What it builds on is
there: a macro's rights are enforced, and the phone ops are served. The
measurements are in `kakaotalk/docs/findings.md` of puppetroid-adapters.

1. **Fetch a file.** The adapter opens the chat for 2 to 3 seconds and starts
   the download. It then reads the file from the app's folder. It has to recover
   the messages that came while the chat was in front. Several photos of one
   message belong here.
2. **Send a file.** A share that names no chat keeps the chat closed.
   [Files and shares](not-built.md#files-and-shares) designs a share that names the
   chat, which opens it. Settle which of the two is built, and change the design
   before any code.

## Beside the tracks

| Item | State |
| --- | --- |
| Read an MMS store in less time | On the emulator, `sms.read` took 0.05 seconds for 1,000 SMS, and 8 to 11 seconds for 1,000 MMS. The limit was 2 seconds. The companion asks Android for the address and the parts of each MMS, one MMS at a time. The owner gives up after 30 seconds, so a phone that is slower and holds many MMS may never finish its first read. A limit on the MMS of one read would keep each read short. The real phone holds too few rows for this measure. Its first read of the whole store took 0.4 seconds for 10 rows |
| Measure on the real phone: horizontal swipes, and the changes of a screen over MCP | Can run now |
| The stream with 3 readers | It took 1.50 and 1.79 times as long as before several clients could read one chat, and the limit was 1.5. It was merged with that known. Speed it up when a third reader comes |
| Notification latency and reply time with the audit and the claims, and the time until a new SMS row reaches the stream | Never measured. The limits were 10 % and 10 ms more than without, and 2 seconds |
| Back up the message stores | No store has a backup, and root on the host reads them in clear |
| Find why the first call or text of a run gets lost | It happened to the emulator in three runs of `calls` and in one of `sms`. Nothing in Android's log showed the call. The first call or text of 84 fresh emulators arrived, 48 of them after 90 seconds at rest. Both checks print Android's log when it happens again |
| Narrow root on the phone's host | A change of the host's configuration. Only the operator's hardware-backed key logs in as root, and no key of a host that runs agents does. The operator chose no touch for that key when it deploys, and accepted the risk. The operator's account leaves `wheel` and joins `puppetroid.operators` and `systemd-journal`, which cover the everyday tasks. A mistake locks the operator out, so a login at the console comes first |
| Revoke the phone's USB debugging authorizations once, and accept only the host's key | By hand on the phone. See [the trust boundary](../design/boundary.md#the-phone-acts-without-the-host) |
| Whether a host turns on the MCP adapter for the screen | Open |
| Handoff, remote view, `device.info` | Designed and [not built](not-built.md#not-built-yet). How an operator attaches to a session is to be [discussed again](screen.md#open) |
| A limit on dangerous actions for the CLI and for MCP | Deferred by the operator |

## Not planned

- Adapters inside the owner's process. Each adapter keeps its own process and
  user, because that is what the owner tells them apart by.
- A policy language, and a language for macros.
- A generator for new adapters. A second app will show what repeats.
