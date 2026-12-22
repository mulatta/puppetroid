# Roadmap

This page says what comes next and in which order. Each track has a plan of
its own with one task for each change. A task there lists what it builds and how
it is checked.

| Track | At the end | Tasks |
| --- | --- | --- |
| Files | A chat client gets every file that reaches the phone without the screen, and hears of the others | [file-plan.md](file-plan.md), F1 to F6 |
| Access | An adapter states its rights in one file, and the owner checks each op of a macro against it | [access-plan.md](access-plan.md), G0 to G4 |
| Chats over MCP | An agent reads the chats that the operator allowed, and sends where the operator lets it | [chat-mcp-plan.md](chat-mcp-plan.md), M1 to M4 |
| Calls | An agent answers the phone, and calls the numbers that the operator allowed | [call-plan.md](call-plan.md), K3, K4a, K4b and K6, and [call-api-plan.md](call-api-plan.md), K5 and K7 to K9 |

## Order

A stage starts when the tasks that it waits for are done. Tasks of one stage
run side by side.

| Stage | Tasks | What you can do after it |
| --- | --- | --- |
| 1 | F1, F2, G0, M2 | Nothing new. The three tracks have what they build on |
| 2 | F3, F4, G1, M1 | |
| 3 | F5 | Hermes gets the attachments of an MMS, and says that a KakaoTalk video or document came |
| 4 | F6, G2, M3 | |
| 5 | G3, M4 | An agent reads KakaoTalk and SMS over MCP. A macro is tested without a phone |
| 6 | G4 | KakaoTalk's rights stand in one file |
| 7 | [KakaoTalk's screen](#kakaotalks-screen) | Files out of a KakaoTalk chat, and files sent to one |

```text
 Files    F1 ───────────────┐
          F2 ─┬─▶ F3 ───────┼─▶ F5 ─▶ F6
              ├─▶ F4 ───────┘
 MCP          └─▶ M1 ─┬─▶ M3 ─▶ M4
          M2 ─────────┘
 Access   G0 ─┬─▶ G2 ─▶ G3 ─▶ G4 ─▶ KakaoTalk's screen
          G1 ─┘
 Calls    K3 ──┐
          K4a ─┴─▶ K4b ─▶ K5 ─▶ K9 ─┬─▶ K7 ─▶ K8
                                    └─▶ K6
```

The calls wait for no other track. K4b needs only the first call of K3, which can
start on any day on which the operator has time for it. K9 answers incoming calls
first, and the parts of K5 and K9 that need no phone can start after K4a.

## What waits for the operator

| Task | What the operator does |
| --- | --- |
| F1, F4, F6, G4 | Approves the merge in puppetroid-adapters |
| G2, M1 | Reviews before the merge, because it changes who may do what |
| F5, M4 | Deploys. M4 also needs a token for the new client |
| K3 | Opens the pairing window, places the test calls, and decides whether to read the caller's number |
| K5, K7 | Reviews before the merge. K7 lets a client place calls that cost money |
| K9 | Decides what the agent may say and agree to, and whether it says that it is an agent |
| KakaoTalk's screen | Decides whether to start |

## KakaoTalk's screen

No plan exists yet. It is written once G2 works, and it needs the operator's
word first. The measurements are in `kakaotalk/docs/findings.md` of
puppetroid-adapters.

1. **Fetch a file.** The adapter opens the chat for 2 to 3 seconds and starts
   the download. It then reads the file from the app's folder. It has to recover
   the messages that came while the chat was in front. Several photos of one
   message belong here.
2. **Send a file.** A share that names no chat keeps the chat closed. This
   replaces C6 of [contract-plan.md](contract-plan.md#c6-files-and-shares).

## Beside the tracks

| Item | State |
| --- | --- |
| Measure on the phone: the warm uiautomator server, horizontal swipes, the changes of a screen over MCP, and the check of a node ID | Can run now |
| Find why the `calls` and `companion` checks fail now and then | The cause is not known |
| An unlock of the phone that records only a keyed hash | Planned in [control-plan.md](control-plan.md#open). `input.text` records the length as well |
| Whether a host turns on the MCP adapter for the screen | Open |
| How an operator attaches to a session | To be discussed again |
| A limit on dangerous actions for the CLI and for MCP | Deferred by the operator |

## Not planned

- Adapters inside the owner's process. Each adapter keeps its own process and
  user, because that is what the owner tells them apart by.
- A policy language, and a language for macros.
- A generator for new adapters. A second app will show what repeats.
