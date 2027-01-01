# Roadmap

This page says what is left and in which order. [The design](../design/overview.md),
[the chat core](../design/chat.md) and [the trust boundary](../design/boundary.md) say what exists.
A plan holds one task for each change, with what it builds and how it is
checked.

| Track | At the end | Tasks |
| --- | --- | --- |
| Chats over MCP | An agent reads the chats that the operator allowed, and sends where the operator lets it | [Turn it on for an agent](chat-mcp.md#turn-it-on-for-an-agent) |
| Screen | A picture of the screen works on the real phone, and a phone unlocks without its password in the audit | [The tasks of the plan for the screen](screen.md#tasks) |
| Calls | An agent in Hermes answers calls and places them on the real phone, and the operator judges the API stable | [The checks of the audio link](calls.md), and [the plan for the call API](call-api.md) |

## Order

The chats and the screen wait for no other track. The calls go in this order:

1. Check [the audio link](calls.md#the-audio-link-on-the-real-phone) on the real phone,
   and [answer a call](call-api.md#answer-a-call-on-the-real-phone) there through the
   service.
2. [Place a call](call-api.md#place-a-call-on-the-real-phone) on the real phone. This
   does not wait for the checks of step 1. It shows whether a client can tell that the
   other party picked up.
3. [Answer calls in Hermes](call-api.md#answer-calls-in-hermes) on the real phone. The
   plugin is built.
4. [Judge whether the API is stable](call-api.md#judge-whether-the-api-is-stable).
5. [Take a call over on a softphone](call-api.md#take-a-call-over-on-a-softphone), which
   is not designed.

[Announcements](call-api.md#announcements) and
[numbers for each client](call-api.md#numbers-for-each-client) are put off.

## What waits for the operator

| Task | What the operator does |
| --- | --- |
| Chats over MCP | Makes a token for the new client, deploys, and gives the agent its chats |
| The audio link on the real phone | Deploys the audio link, places the test calls, and sets the carrier's forwarding for one of them |
| Answering and placing a call on the real phone | Approves the test calls. A placed call costs money |
| Answering calls in Hermes | Approves the test calls, and names the chat that gets the accounts |
| Judging the API | Approves the test calls, deploys, and judges whether the API is stable |
| Root on the phone's host | Decides, and first tries a login at the console by hand. See [Beside the tracks](#beside-the-tracks) |
| The measures of [the plan for the screen](screen.md#tasks) and of the SMS store | Allows the use of the real phone |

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
| Handoff, remote view, `device.info` | Designed and [not built](not-built.md#not-built-yet). How an operator attaches to a session is to be [discussed again](screen.md#open) |
| A limit on dangerous actions for the CLI, and inside the apps of an MCP adapter | Deferred by the operator |

## Not planned

- Adapters inside the owner's process. Each adapter keeps its own process and
  user, because that is what the owner tells them apart by.
- A policy language, and a language for macros.
- A generator for new adapters. A second app will show what repeats.
- A replay of runs of the Quint model against the call service. It was built and taken
  out again, because its check found next to nothing in nearly 400 builds.
