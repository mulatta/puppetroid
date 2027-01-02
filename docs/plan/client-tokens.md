# Plan: a token for every client

A client is a person or an agent that works on the phone itself: its screen, its shell, its
declared state and its audit. Today the
command line proves itself by its Unix user, and the MCP adapter asks for a token. At the
end of this plan every client comes in over the network with a token, and the owner alone
decides what the token may do. A ticked box below is built and
proved.

The chat service and the call service keep their own tokens and their own ports. Such a
token reaches chats or calls and never the screen, and its operator takes it away in the
config of that service.

## What the operator decided

- The owner checks the token and the rights. A separate program, the gateway, opens the port
  and decides nothing.
- A security key for the strong rights comes after this plan.
- A token does not end by itself. Taking it out of the config ends it at once.
- One token is for one phone.
- A person takes the phone. The running action of an agent is then cut off.

## The structure

```text
command line, MCP agent ──address + token──▶ gateway ──client socket──▶ owner ──adb──▶ phone
KakaoTalk, SMS, calls ─────────────────────────────service socket──▶ owner
Hermes ──chat token──▶ chat service
```

| Part | Checks | Keeps |
| --- | --- | --- |
| Gateway, `puppetroid-owner gateway` | The size and the form of a request. It refuses a request with an `Origin` | Nothing. It opens one connection to the owner for each request |
| Client socket, new | The token, in `hello`. Only the gateway's Unix user can open it | |
| Service socket, `owner.sock` | The Unix user, as today. Protocol 2 stays, so no adapter is rebuilt | |
| Owner | The token, the right, the turn and the screen, in this order | The hashes and the rights, the last screens of each client, the turn, the audit |
| Client's machine | | The address and where the token is, in `services.json`, which `puppetroid-client` reads today for the chats |

The port is on loopback until the host names another address. It has no TLS, so that
address is one of a VPN. SSH is for the host's administrator and no longer carries
commands for the phone.

## The types

```python
@dataclass(frozen=True)
class Client:
    name: str
    device: str
    screen: Whole | Apps | None
    read_only: bool
    powers: frozenset[Power]

class Power(StrEnum):
    TAKE = "take"
    SHELL = "shell"
    CONFIGURE = "configure"
    AUDIT = "audit"
    SERVICES = "services"

type Who = Client | Adapter | Unnamed | Unregistered

@dataclass(frozen=True)
class Shown:
    version: int
    package: str
    record: int | None
    nodes: bytes | None
    elements: Mapping[str, int]
    taken: Taken | None
```

Every op takes its phone from `Client.device`. A request that names another phone is refused,
and the audit, the rights and the services that a client sees are those of its phone. The
owner checks the right when the request comes and again when its turn comes.

`Whole` and `Apps` are the types that the MCP adapter has today, with their list for
pictures. `decide` in `access.py` stays the one gate. No type says whether a client is a
person. `Cli` goes away in the last step.

| Right | Allows | Advice for a person | Advice for an agent |
| --- | --- | --- | --- |
| `apps` | Reads and touches in the listed apps, or in all | all | a list |
| `capture` | Pictures of the listed apps. A picture shows more than the nodes | all | none, or a list |
| `readOnly` | Takes the touches away | false | false |
| `take` | Takes the phone and cuts off what runs | yes | no |
| `shell` | `device.shell`, which no app list binds | when needed | no |
| `configure` | `device.observe`, `device.plan`, `device.reconcile` | yes | no |
| `audit` | Reads the audit, with what every other client saw | yes | no |
| `services` | Runs the commands of a service, such as `chats allow` | yes | no |

## What was tried before this plan

| Question | Result | Decision |
| --- | --- | --- |
| Does one connection to the owner for each request cost too much? | 0.29 ms for each request against 0.10 ms with a connection that stays, median of 500 on loopback with a stand-in for the owner | The gateway keeps no connection |
| Can the command line work without a lease? | On the emulator a read takes 0.12 s in a lease and 0.66 to 0.72 s outside one, because the owner starts the server on the phone for each op | The server has to stay for as long as a client keeps the screen. That is step 1 |

## The steps

Each step is one pull request. They land in this order.

| Step | Waits for | Touches |
| --- | --- | --- |
| 1. Keep the server during a hold | nothing | `owner.py`, `turn.py` |
| 2. Clients and their rights | nothing | `config.py`, `peer.py`, `access.py`, `socket.py`, `audit.py`, the module, the contract |
| 3. Screens in the owner | 2 | `socket.py`, a new `screens.py`, `mcp.py`, `spec/shown_screen.qnt` |
| 4. The gateway, and MCP through it | 1, 3 | a new `gateway.py`, `mcp.py`, the module |
| 5. The command line with a token | 4 | `src/puppetroid_client`, `script.py`, `cli.py` |
| 6. Remove the old way in | 5 | `peer.py`, `hosts.py`, `cli.py`, `adapters/cli.nix`, `spec/write_turn.qnt` |
| 7. Take the phone | 2, 3 | `turn.py`, `owner.py`, `spec/write_turn.qnt` |

Steps 1 and 2 can be built at the same time. Step 7 can be built beside 4, 5 and 6. Steps
3 to 6 wait for each other. Between steps 4 and 6 both ways in exist on `main`, so no host
is deployed from there. Steps 5 and 7 change how a person works, so the operator looks at
them before they land.

Three checks belong to every step. They are not repeated below.

- [ ] Each rule is taken out alone, and a test goes red.
- [ ] An agent that did not build the step judges the exact commit.
- [ ] The docs say what the code does, and the reference is generated again.

### 1. Keep the server during a hold

Builds: the server on the phone stays while [a hold](../design/screen.md#the-hold-of-an-agent)
lasts, and ends with it. `serverIdle` goes on to say what happens without a hold.

- [x] Unit: the second op of a hold starts no server. The end of a hold for each of its
      reasons stops it.
- [x] Live: on the emulator an agent reads ten times over MCP. The audit shows one start.
      An accessibility service of the test app is bound again when the hold is over.
- [x] Perf: the median of 20 reads outside a lease, which is 0.66 to 0.72 s on `main`.
      More than 0.2 s fails.

### 2. Clients and their rights

Builds: `puppetroid.clients`, the client socket, `hello` with a token, and the rights. The
audit names `client:<name>`. Its new rule `secret` records nothing of a token. Wrong tokens
are counted in one record for each minute.

- [x] Unit, written first: one test for each no of the table of rights, for a missing, a
      wrong and a revoked token, and for root without one.
- [x] Unit: a reload without the client closes its connections, and an op that waits never
      reaches the phone. The same holds for a client that keeps its token and loses the
      right while its op waits.
- [x] Unit, with two phones under one owner: a token for one runs nothing on the other, and
      reads no record and no picture of it.
- [x] Unit: the hold belongs to the client and its phone. Another writer still waits after
      the connection that read has closed. `done` and the end of the time let it go.
- [x] Live: on the emulator a client with one app reads it, and another app in front shows
      nothing. After a revocation the phone's input record shows no touch. A canary token is
      in no file of the audit, no journal line and no process list.
- [x] Live: 10000 wrong tokens add less than 100 kB to the audit.
- [x] Perf: the time of `hello`. More than 5 ms at the median fails.

### 3. Screens in the owner

Builds: the owner gives each screen a name and each element its number, for each client and
not for each connection. A write names its screen. The owner returns the screen before, so
that MCP can go on to show only the lines that changed. The MCP adapter keeps its own
tables until step 4, because its clients share one connection that the owner cannot tell
apart.

"Changed" means what it means today: something wrote to the phone through the owner, or,
for a tap on a picture, the window is another one. An app that redraws its own window goes
unnoticed.

- [x] Unit: a write on a screen that changed runs nothing. A name of another client, of an
      older start, or that dropped out of the table is refused. So is one from before the
      client lost a right.
- [x] Unit: a redraw in the same window goes through. The test keeps the limit in sight.
- [x] Model: `shown_screen.qnt` holds with the table in the owner, and each of its rules
      breaks it when taken out.
- [ ] Live: two connections of one client. The first reads, the second taps, and the audit
      links the tap to the read without a guess.
- [x] Perf: the memory of the owner with 20 clients that each fill their table with the
      largest screen of the tests. The step sets the limit from the first run. With 64
      different screens of 1000 nodes for each client, the owner grew by 51 MB, and the
      tables hold 12 MB of it.

### 4. The gateway, and MCP through it

Builds: `puppetroid-owner gateway` with `/mcp` and one path for the ops, as a service with a Unix
user of its own. `adapters.<name>.screenMcp` and `adapter-mcp` go away in the same step, and
the module says what to write instead. The adapter's own tables go with them.

`screenMcp.apps` also declares each app installed today. Without that, a phone with
`unlistedApps = "remove"` would lose the app at the next reconcile. So the apps of a client
declare the same.

- [x] Unit: the tools, their texts and the contract of MCP stay as they are. Two texts
      differ. An agent without the right to capture reads that its client has no right to
      `screen.capture`. The contract points to another page for how the lines are made.
      Without an owner, MCP answers 503 and no text.
- [x] Unit: the declaration of the phone is the same before and after the change of the
      config, with `unlistedApps = "remove"`.
- [ ] Live: the MCP check of the emulator passes through the gateway with the same token.
- [ ] Live, as an attacker: with the gateway's Unix user, open the service socket, the adb
      socket and the audit. Ask for an op without a token. All of it fails.
- [ ] Live: kill the gateway during an op. KakaoTalk's service still sends, and the next
      request works.
- [x] Perf: the gateway adds less than 5 ms to a request at the median, on loopback. Measure
      it again with 20 ms of delay in the network, as a fact and not as a limit. It added
      1.5 ms to a `screen.read` of 4.2 ms, and 1.7 ms with MCP. The adapter before it added
      43 ms. With a round trip of 20 ms the gateway added 23 ms on a connection that stays,
      and 43 ms on a new one.

### 5. The command line with a token

Builds: the kind `screen` of `puppetroid-client`, with the commands for reading and
touching, `run`, `shell`, `observe`, `plan`, `apply`, `audit`, `access`, and the commands of
a service. A script runs on the client's machine. Before it runs, a new op gives the owner
its text and returns the id that each op of the script names. When the owner cannot keep the
text, nothing runs. The commands of a service go over a socket that only the owner opens,
because the one of today exists only for a host with `operators`.
The program of the host becomes `puppetroid-owner`, because two programs cannot both be
`puppetroid`.

- [x] Unit: no command takes a token as an argument. A token file that others can read is
      refused.
- [ ] Live: from a second VM that has no account on the host, read, tap, run a script in two
      parts, run `shell`, and allow a chat. A tap after a change in between is refused.
- [ ] Live: two scripts run at once under one token, and the audit keeps them apart.
- [ ] Live: `chats allow` works on a host whose `operators` is empty.
- [ ] Live: cut the network in the middle of a script. The phone is free again when the hold
      is over, and the last record says what ran.
- [x] Perf: a script of 20 reads and taps, against the same script on `main`. More than 1.5
      times the time fails on loopback. Report it with 20 ms of delay too. The emulator took
      16.8 s for 20 reads and 20 taps the old way on the host, 17.2 s over loopback, 17.0 s
      from another machine and 16.9 s with a round trip of 20 ms, as the median of 7 runs,
      and of 5 with the delay. The phone's own time limits all of them. A tap took 0.5 s of it.
- [ ] The operator uses it once before it lands.

### 6. Remove the old way in

Removes: `operators`, its group and its polkit rule, `hosts.json` and the commands over SSH,
`Cli`, the lease of the command line, and the sockets of the adapters' commands for a group.
`--direct` stays for root while the owner is stopped, and refuses every other user.

- [x] Unit: a config with `operators` stops the evaluation with a message that names
      `clients`.
- [ ] Model: `write_turn.qnt` holds without operators.
- [ ] Live: a user of the host without a token gets nothing from either socket, and neither
      does root. All VM checks pass.
- [ ] Perf: none. The step adds no path. The checks of step 5 run again.

### 7. Take the phone

Builds: a client with `take` gets the turn at once. The running action of the other client
or of a service is cut off. A service that cannot know whether its message went out says
`unknown`, and never sends again by itself. The owner answers `take` only after it knows
that the old action has stopped. When it cannot know, it says so, and the taker decides.

- [x] Model: `write_turn.qnt` holds with `take`, and nobody else writes after it.
- [ ] Live: a client takes the phone during a swipe of 10 seconds and during the sharing of a
      file. After the answer, the phone's input record shows nothing of the other party, and the
      test app that receives the file gets nothing. The service says `unknown`, also after it
      starts again.
- [x] Perf: the time until the phone is the taker's, 20 times during a swipe. The step
      measures `main` first, where the taker waits for the action. More than 1 s at the worst
      fails.
- [ ] The operator looks at it before it lands.

## What this plan does not show

- The real phone and the Raspberry Pi. Each number here is of an emulator or of loopback.
- An agent that runs as the person's Unix user. It reads the person's token file. The docs
  say to give the agent a user or a machine of its own.
- A network without a VPN. HTTPS comes with the planned page in the browser.
- A client that reads the audit sees passwords that somebody wrote into a command.
- Two owners at once. `--direct` takes no lock that an owner would respect.
- An attacker in the gateway. They get the tokens that pass while they are in it.

Two sentences of the design change with this plan. [The screen](../design/screen.md#decisions)
says that no HTTP API serves the screen, and [the overview](../design/overview.md) says that
an operator comes through the owner's socket.
