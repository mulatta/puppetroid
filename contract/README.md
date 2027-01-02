# What the two sides of a link agree on

Each file here writes down what the two sides of one link send and expect of
each other. Both sides test against the file, so a change on one side fails a
test until the other side and the file agree again.

The files lie in two directories, by who depends on them.

| Directory | Who depends on it | What it promises |
| --- | --- | --- |
| [`public/`](public) | clients that are built apart from puppetroid: an adapter in another repository, the [Hermes plugin](../hermes/README.md), an agent | a version, and a rule for the changes that an older client still reads |
| [`internal/`](internal) | the owner and the two apps that this repository builds for it | nothing to a client outside. Both sides and the file change in one commit |

## Public contracts

These files have clients that do not ship with the owner. An adapter may live
in another repository and be written in another language. The Hermes plugin
runs inside Hermes and imports nothing of puppetroid. An agent reaches the
chat adapter and the gateway over MCP. A change here therefore meets
clients that were built before it.

| File | What it lists | Checked by |
| --- | --- | --- |
| `owner.json` | the owner's sockets `owner.sock` and `client.sock`: their protocol version, and each op with the peers that may call it, the claim it needs, how it meets the device's write turn, the kind, the audit rule, the meaning and the limits of each argument, the fields of its result, and the refusals of its own | `tests/test_contract_owner.py` for the owner and for the ops that take the turn in `spec/owner.qnt` |
| `chat-api.json` | the HTTP API of a chat adapter: each route with its method, its path, whether it needs a token, the fields of its request with what each means and its limits, its status, and the shape of its answer with an example, and the status of each error | `tests/adapter/chat/test_contract_chat_api.py` for the adapter, `hermes/chat/tests/test_contract.py` for the Hermes plugin |
| `calls-api.json` | the API of the call service: what a client does, the rules under which the API grows, how a client orders what it learns, how a program knows its own hold and gives one up, what outlives a restart, the order in which the service judges a request, each route with the shape of its answer and an example, each value of a call and what it means, the messages of the WebSocket with their fields and their order, each close code and what the client does next, the status of each error, and the limits | `tests/adapter/call_service/test_contract_calls_api.py` for the service |
| `gateway-api.json` | the HTTP API of the gateway for the ops of the owner: what a client does, what each answer says of the op, the rules under which the API grows, the route with its request and its lines, the status of each error, and the limits | `tests/test_contract_gateway.py` for the gateway |
| `chat-mcp.json` | the chat adapter's instructions and tools over MCP, and each answer of a tool with its shape, what it means and an example | `tests/adapter/chat/test_contract_chat_mcp.py` for the adapter |
| `voice-api.json` | the API between an agent and the voice program that carries its voice in a call: what an agent does, the rules under which the API grows, how the events are ordered, how an answer is given in pieces, what a second agent, an agent that is gone and a restart mean, each route with its request and an example of its answer, each event, each value and what it means, each error and what the agent does then, and the limits | `tests/voice/session/test_api.py` for the program, and `tests/voice/session/small_agent.py`, an agent that is written from this file alone |
| `mcp.json` | the gateway's protocol versions of MCP, its instructions, and its tools: the answer of `tools/list`, each tool's name, description and input schema, and the text of each tool's answer | `tests/test_contract_mcp.py` for the gateway |

A public file owes its clients two things. One is a version. The other is a
rule that says which changes raise the version and which changes an older
client reads over. `owner.json`, `gateway-api.json`, `calls-api.json` and `voice-api.json` have both.
The other three have a version at most, and no rule:

| File | Its version | When the version rises |
| --- | --- | --- |
| `owner.json` | `version`, the protocol of the socket | when a peer of the last version would be refused or misread. [owner.json](#ownerjson) lists the changes that raise it and the ones that keep it |
| `gateway-api.json` | `/v1` in the path, for the form of a request and of its lines. The ops in them have the version of `owner.json` | when a client of the last version would be refused or misread |
| `calls-api.json` | `/v1` in the path of each route | after the first release, when a client of the last version would be refused or misread. Its `rules` list the changes that raise it and the ones that keep it |
| `voice-api.json` | `version`, which the agent and the program tell each other when the agent connects | when an agent of the last version would be refused or misread. Its `rules` list the changes that raise it and the ones that keep it |
| `chat-api.json` | `/v1` in the path of each route but `/healthz` | no rule is written |
| `chat-mcp.json` | none in the file. [The chat core's MCP](../docs/design/chat.md#mcp) names the MCP versions that the service speaks | no rule is written |
| `mcp.json` | `versions`, the MCP versions that the gateway speaks. The instructions and the tools have no version | no rule is written |

### How a contract says what a value means

A public file names values: the arguments of an op, the fields of a result,
the parameters of a route. Each named value is an object of the words below.
Every public file uses the same words, so that the generator renders them in
one way and a reader learns them once. They are the words of JSON Schema that
`mcp.json` holds already, and `required`.

| Word | Says |
| --- | --- |
| `kind` | the kind of the value, one of the kinds of its file |
| `description` | what the value means, in sentences. A rule that the value follows stands here with the reason for the rule |
| `required` | true when the value is always there: the request is refused without the argument, or every answer has the field. Left out, it is false |
| `minimum`, `maximum` | the least and the greatest integer that the code takes |
| `minLength` | the least number of characters of a string |
| `enum` | the strings that the value may be |
| `default` | the value that the code uses when the argument is left out |

For example, an argument of `sms.read` in `owner.json`, which adds the
`audit` rule of that file:

```json
"limit": {
  "kind": "integer",
  "audit": "plain",
  "description": "The most rows that the read returns.",
  "minimum": 1,
  "maximum": 1000,
  "default": 1000
}
```

Every word but `kind` and `description` holds a constant that the code
enforces, so that a test can check it against the code. A limit or a default
that the host's config sets is no constant, such as a timeout of at most the
device's `leaseTimeout`. It stands in `description`.

A `description` is Markdown. So is the `description` of an op, a route or a
tool, which says what the whole request does. The generator copies each to
the page of its file in `docs/reference`, so a link in a description is
relative to that directory.

The reason for a rule has no word of its own. It stands in the `description`
of the thing that the rule binds: of the argument when the rule is about one
argument, of the op when it is about the whole op, and of the option when it
is an option of the NixOS module. The rule and its reason are one sentence,
or the reason is the next sentence, so that nobody reads one without the
other.

### owner.json

Adapters and the CLI send ops to the owner over `owner.sock`, and clients with a
token over `client.sock`. The design's
[socket section](../docs/design/owner.md#the-socket) says what each op does.
This file lists what a caller and the owner must agree on, the results too. The
package carries it as `puppetroid/owner.json`, and the owner reads its
version, the peers, the claim and the turn of each op, and the audit rules of
its arguments from there. The adapter package carries it too, for [the fake
owner](../docs/design/adapters.md#testing-an-adapter) of the adapters' tests.
`src/puppetroid/owner.json` is a symbolic link to this file, so the source
tree holds its text once and both packages are built from it.

`version` is the protocol of the socket. An adapter names it in `hello`,
and the CLI sends it as `protocol` with each request. A CLI request without
`protocol` counts as protocol 1, which the CLIs before that field spoke. The
owner refuses a request of another protocol with an error that names both,
before it looks at the op, so an old CLI never sees `unknown op` for an op
that moved. The version changes when a peer of the last version would be
refused or misread: an op or an argument that goes away or is renamed, a
kind that changes, an argument that becomes required, or a peer that may no
longer call an op. A new op, a new optional argument, or a new peer of an op
keeps it. `token` of `hello`, the peers of a client, and `clients` in the
result of `access.list` came this way. So did `screen` and `element` on the writes and
`name`, `element` and `before` in the results, which only a client sends and gets.
The value `name` of `then` and the ops `script.open` and `service.run` came so as well. An
owner from before refuses each of them by its name, before it does anything.
`adapter` of `hello` is optional since then, because a client has no name to say, and the owner still refuses a `hello` on
`owner.sock` without it. `version` in the results of the reads, `capture` of
`screen.capture` and `selector` of `input.text` are optional for the same reason. Every
caller on `owner.sock` still gets the first two and has to send the third. A `claim` on an op keeps it too. It changes no request and no
result, and the host's config, which the version cannot describe, decides
whom the owner refuses. A new version would make every adapter fail at
`hello` until it is rebuilt, the adapters that act on nothing included.
Moving the lease and the screen ops from `adapter` to `screen` keeps it
for the same reason: no request and no result change, and the host's
config decides which adapter is `screen`. `seen` on the writes, `version`
in the results of the reads, and the reason `stale` keep it too: an
optional argument and fields that an old caller does not read. `then` and
`rest` on the writes, and `screen` in their results, keep it for the same
reason. `checkable` and `parent` in a node keep it too, and so does `reason`
beside the `error` of a refusal. `grant` on `lease.open`, `app` in its
result, and the reason `outside_grant` keep it too. Only an adapter with
`grants` in the host's config sends or reads them, and the owner refused each
op on the screen to such an adapter before. `version` beside that reason keeps
it as well, and so does the value `outside_grant` of `unread`, which only an
adapter with `apps` meets, and the value `not_recorded`, since a caller that does not
know it finds no `screen` either. `unread` of `device.shell` keeps it as well: only the
CLI of the same package sends that op, and without `unread` the answer is as it was. `record` beside a screen and `saw` on the writes keep
it too. An owner from before reads over `saw`, except for an adapter with `apps`, whose
write it refuses and names. `why` of an `ended` event may be
`audio_link` or `unattended` only on a device that declares an audio link, so
these values keep it as well. `held` on `call.end` keeps it too: an owner from
before reads over it, and then ends the call in any state. `unless_in_use` on
`lease.open` with its reason `screen_in_use`, and the op `screen.done`, keep it
as well: an owner from before reads over the argument of an adapter with
`grants`, and the lease then waits as every lease did. It refuses the argument
and the op to an adapter with `apps`, and names them.

Version 2 came with `given` on `call.audio` and the frames `given` and
`carried`. The argument is optional and only an adapter that asks gets the
frames, which alone would keep the version. An owner of version 1 reads over
the argument and sends neither frame, though. An adapter that records a call
from these frames would then write silence for its own audio and call the
file whole, which is a peer that is misread. So the version rose, an owner
of version 1 refuses the `hello` of such an adapter with an error that names
both versions, and no recording starts. The same version tells an adapter of
every outgoing call of the SIM, with null as the `request` of one that no dial
is tied to. An adapter of version 1 takes each `dialing` event for the call of a
dial of its own.

`frames` gives the byte that names each kind of frame. A frame is that byte,
two bytes of the payload's length in network order, and the payload.
[The audio of a call](../docs/design/calls.md#the-audio-of-a-call) says what each
kind holds and who sends it. The owner's test compares the codec of the
adapter library, which the owner uses too, with this list.

`ops` holds one entry per op. `peers` lists who may call it:

| Peer | Who |
| --- | --- |
| `hello` | a connection from an adapter's user on `owner.sock`, or from the gateway's user on `client.sock`, before its `hello` |
| `adapter` | an adapter after its `hello` |
| `notifications` | an adapter whose `requires` names an app with `notifications` |
| `sms` | an adapter whose `requires` sets `sms` |
| `calls` | an adapter whose `requires` sets `calls` |
| `screen` | an adapter whose `requires` sets `screen`, or one with `grants` or a list of `apps` |
| `cli` | a connection from root, the owner's user, or an operator, which says no `hello` |
| `client.apps` | a client whose `apps` in the host's config name an app, or are `"all"` |
| `client.touch` | such a client without `readOnly` |
| `client.capture` | such a client whose `capture` names an app |
| `client.shell`, `client.configure`, `client.audit`, `client.services`, `client.take` | a client with this right |

A client is no `adapter` and no `cli`. An op without a `client` peer, such as
`lease.open`, is refused to every client. An adapter with `notifications`, `sms`, `calls` or `screen` is an `adapter`
too. The owner works out which of these a connection is at each request, and
answers the op when its `peers` names one of them. No handler checks the peer
again, so who may call an op changes here and nowhere else.

For an adapter with `grants`, `screen` opens the ops only as far as [the grant
of its lease](../docs/design/screen.md#the-screen-of-a-macro) goes. That limit is not
in this file. `GRANTED` in `src/puppetroid/adapter/access.py` lists the
arguments of each op that a grant allows, and the owner refuses every other
argument to such an adapter. `tests/test_grants.py` walks this file. It fails
when an op with the peer `screen`, other than `lease.open` and `lease.close`,
has no entry there, or when the test's own tables of allowed and refused
requests leave out an op or an argument. The rows below that name an adapter
with `screen` and no lease, or with `seen`, do not hold for grants.

For an adapter with `apps`, `screen` opens the ops as far as
[its list of apps](../docs/design/screen.md#the-apps-of-an-adapter) goes. `LISTED`
in the same file lists the arguments that the list allows, and
`tests/test_screen_apps.py` walks this file in the same way. The same list holds
a client with `apps`.

`claim` marks an op that acts on a channel, and names the kind of claim it
needs: `notifications`, `sms` or `calls`. An op without `claim` needs none.
After the peer check, the owner works out the key of the claim and refuses
the op to an adapter whose `claims` in the owner's config lack it, with the
error `adapter '<name>' holds no claim <key>`:

| `claim` | The key |
| --- | --- |
| `sms` | `sms` |
| `calls` | `calls` |
| `notifications` | `notifications/<package>`, where the package is the argument `package` of an op that has one, and otherwise that of the notification that `session` and `key` name, as the companion posted it |

The owner keeps the package of the 500 keys that the companion posted last,
for the session of the link that is up. Each link starts with the keys that
were not removed, and a key that is removed later stays. When the key is
outside that map, the link is down, or `session` is another one, the owner
names no claim and sends nothing, and the op answers `unknown_key`,
`not_connected`, or `session_ended` whatever the adapter claims. A `cli` peer
is not checked against claims. The op's record carries the key in `claim`
whenever the owner named one.

`turn` says how the op meets the write turn of its device:

| Turn | The op |
| --- | --- |
| `lease` | needs a lease of its connection, and runs inside that lease's turn |
| `lease or alone` | runs inside a lease of its connection; a client, and an adapter with `screen` and no lease, may run it alone. It then waits for the turn, has it for this op, and begins or goes on with [the adapter's hold](../docs/design/screen.md#the-hold-of-an-agent) |
| `lease or seen` | runs inside a lease of its connection; an adapter with `screen` and no lease may run it alone with `seen`, and a client with the name of a `screen`, in its hold too, and the owner refuses it with `stale` when another write ran since that version |
| `takes` | waits for the turn and holds it: `lease.open` until the lease ends, `device.reconcile` for one run, `device.shell` for one command, `notifications.act` for one action, unless the adapter that calls it holds the lease: the action is then an op of that lease |
| `cuts` | cuts off what another party does, and takes the turn from whoever has it: `device.take`, until the taker gives the phone back or leaves it idle |
| `none` | neither waits for the turn nor holds it |

`args` names each argument with its `kind`, its `audit` rule, and [the words
that say what it means](#how-a-contract-says-what-a-value-means). A kind is
`string`, `integer`, `boolean`, `array`, `object`, `point`, which is
`{"x", "y"}`, or `selector`, an object with the fields of a
[selector](../docs/design/screen.md#phone-ops). The audit rule says what the op's
record keeps of the argument:

| Rule | The record keeps |
| --- | --- |
| `plain` | the value as given, when it is of the argument's `kind` and one of its `enum` where it has one, and a keyed hash of any other value |
| `private` | a keyed hash of the value |
| `text` | a keyed hash of the value, and its length in `<name>_len` |
| `digest` | the value as given when it is `sha256:` and 64 hex digits in lower case, and a keyed hash of any other value, so that a request the owner refuses leaves nothing readable that was sent in place of a hash |
| `call` | the value as given when it is the ID of a call that this run of the owner recorded, and a keyed hash of any other value, so that nothing readable is left that was sent in place of an ID |
| `request` | the value as given when it is 32 hex digits in lower case, as an adapter makes the ID of a dial, and a keyed hash of any other value |
| `selector` | `res_id`, `class`, `package` and `index` as given, and a keyed hash of `text` and `desc` |
| `count` | the number of entries of the list, or of characters of the string |
| `device` | nothing in `args`: the record's `device` holds it |
| `secret` | nothing. No other file and no log holds it either |

`result` names each field of the op's result with the same words, without
`audit`. An op that answers `{}` has an empty `result`. A field may also have
the kind `null`, or `{"one_of": [...]}` when its value has one of several
kinds, as in `chat-api.json`. `required` marks a field that every result has,
and the description of any other field says when it is there. The fields of
an object inside a result are named in the description of that field.

`refusals` lists the cases of its own in which the op answers an error. Each
case is an object with a `description` and, when the error carries a code
that a caller can branch on, that code as `reason`. The owner sends the code
as `reason` beside `error`. The refusals that hold for every op are not
listed: a caller that is none of the peers, an adapter without the claim, an
op without the lease that its turn needs, and an argument of another kind or
outside its limits. A result whose `outcome` is `failed` is no refusal of
this list. Its `reason` is a field of the result.

The owner's test starts an owner with fake phones, a fake companion link and
fake adapters, and sends each op an example request of its own. It checks
that:

- the owner's table of ops is the list of `ops`, so an op without an entry
  fails, and the owner refuses such an op to every peer;
- each op answers its example from each peer it lists, and refuses the same
  request from every other peer, clients of each right included;
- each op with a `claim` names one of the three kinds and lists that kind or
  `screen` as its only peer, refuses its example to an adapter that has the peer and not
  the claim with one record that carries `claim` and the error, and answers
  the claimant;
- an op whose turn is `lease` or `lease or seen`, sent without `seen`, is
  refused without a lease, and so is an op whose turn is `lease or alone`
  from a peer without `screen`;
- an op whose turn is `lease or seen` with `seen` is refused to the CLI and
  answers an adapter with `screen` and an old `seen` with `stale`;
- while a reconcile run holds the turn, an op whose turn is `takes`, and an
  op of an adapter with `screen` that runs alone, does not answer and writes
  nothing until the run ends, and every other op answers;
- an example with `screen` is sent by a client that got a screen of that name;
- the values of each example have the listed kinds, a value of another kind
  is refused, and no op reads an argument that is not listed;
- the record of each example keeps each argument by its rule;
- each op has a `description` and a `result`, and each argument, each field
  of a result and each refusal has a `description`;
- the result of each example has no field that `result` does not list, has
  every field that is `required`, and each value has the listed kind and is
  one of the values of the field's `enum`, when it has one;
- an argument that is `required` is in every example, and the op refuses its
  example without it. An argument that is not `required` is left out of an
  example that the op answers;
- an op answers its example with an argument at its `minimum`, its `maximum`
  or its `minLength`, and refuses the same request one beyond it. The
  examples bring each value of an `enum` and no other, and a string outside
  it is refused;
- each example without an argument that has a `default` returns the same
  result, and asks the same of the phone, as with the argument at that
  default;
- with the companion link down, an op that lists the refusal `not_connected`
  answers an error with that `reason`, and no other op answers an error with
  a `reason` that it does not list;
- `spec/owner.qnt`, which tells the write turn model which ops take the
  turn, names the ops whose turn is `takes`.

The test does not check a `description`, a refusal other than
`not_connected`, or a field of a result that no example brings, such as the
`reason` of a `failed` outcome. For a field of a result with an `enum` it
checks only the values that the examples bring. A listed value that no example
brings, such as `unknown`, may be one that the owner never returns.

To change an op, change its handler and its entry. The test then says
whether the two agree.

### chat-api.json

[The chat core's API](../docs/design/chat.md#api) says how the API works. This
file lists what a client such as the Hermes plugin reads and sends.

`routes` holds one entry per route. `path` is the path, with `{name}` for a
part that `params` names. `token` says whether the request needs
`Authorization: Bearer <token>`. `params`, `query`, `headers` and `body` name
the fields that a request may carry. Each field is an object of [the words
that say what a value means](#how-a-contract-says-what-a-value-means). A
part of the path is always there, so `required` stands on the other fields
only. A route whose own `content_type` is `file` takes the bytes of a file as its
body, and its fields stand in `query`. `response` holds the status of an answer that worked and the
shape of its body. A route that streams names the kind of each event in
`events`, and the shape of its `data`. A route whose `content_type` is
`file` answers the bytes of a file with the file's own type. `headers` in
`response` lists the headers the answer carries.

A kind is one of these:

| Kind | A value that |
| --- | --- |
| `string`, `integer`, `boolean`, `null` | has that JSON type |
| `chat_or_alias` | is a string that names a chat by its chat ID or its alias |
| a name in `shapes` | has that shape |
| an object of fields | is an object with exactly these fields, each of its kind |
| `{"one_of": [...]}` | has one of the kinds |
| `{"array": kind}` | is a list whose entries have the kind |
| `{"map": kind}` | is an object with any names whose values have the kind |

`example` and `examples` hold a body of each answer and a `data` of each
event, which a client's tests can serve in place of the adapter. Each error
answers `{"error": <name>}` with the status that `errors` gives it.

The adapter's test checks that:

- the routes of the adapter are the routes listed, by method and by path,
  and the routes without a token are the ones listed with `token` false;
- each example has the shape listed;
- each route answers with its status and a body of its shape, and the
  stream sends each kind of event with `data` of its shape;
- each field of a request has a kind and a `description`;
- a body or a query without a field that is `required`, and a query integer that
  is no number, are refused with `invalid_request`;
- a query integer at its `minimum` or its `maximum` gets the answer of its
  route, and one beyond it is refused. A string of the body or the query that is
  `minLength` characters long is taken, and a shorter one is refused;
- a request without a query field that has a `default` gets the same answer
  as with the field at that default, and another answer with the field one
  above or one below it;
- each listed error comes with its status.

A new field in an answer, a field that goes away, or a kind that changes
fails the test. Change the file with the API, and tell the clients. The test
does not check a `description`.

The test of the Hermes plugin serves the examples in place of the adapter.
It refuses a request of the plugin to a route that is not listed, with a
field that is not listed, without a `required` field of the body, or with a
value of another kind or outside its limits, and each such request fails the
test.

### gateway-api.json

[The gateway](../docs/design/gateway.md) passes the ops of `owner.json` to clients over HTTP.
The file holds what is the gateway's own: `steps`, `outcomes`, which say what became of an
op, and `rules`. `routes`, `shapes`, `errors` and `limits` have the form of
[calls-api.json](#calls-apijson). The `response` of the route has `lines`, each shape that
a line can have and when, and `example_lines`.

The test of the gateway runs it in front of an owner with a fake phone. It checks that each
line has a shape listed, that the route takes each field listed and needs the required
one, that each error comes with its status, and that the limits are the ones in the code.
It does not check a `description` or a sentence.

### calls-api.json

[The call service](../docs/guide/call-service.md#api) serves this API to agents
that are built with different SDKs. Each of them is written from this file or
from [its page](../docs/reference/calls-api.md), and none of them is built with
the service. The file therefore says what each value means and what a client
does next, where `chat-api.json` lists a name.

The version is `/v1` in the path of each route. The first two sentences of
`rules` say what may change under it, before the first release and after it. The
file has no field for a revision before that release, because the service, its
clients and the owner are then built from one. A client of another revision finds
that out from a refused request at best.

A client can only be built on the promise that holds after the release when it
reads over what it does not know, so `rules` tells it how: it ignores an unknown
field, event and message type, and it takes an unknown `state`, `why`, error or
close code in the way that does no harm. The service does not read over an unknown
message. It closes the WebSocket with 1008, so that a client with a fault learns
of it.

`routes` has the form of [chat-api.json](#chat-apijson), with the `content_type`
`websocket` for the route that upgrades. The rest of the file is:

| Key | Holds |
| --- | --- |
| `steps` | what a client does, in order |
| `rules` | what may change in the API before its first release and after it, what a client does with what it does not know, and how long it waits before it repeats a request |
| `revisions` | how `run` and `rev` order what a client learns of a call, whatever brought it and in whatever order it came |
| `holds` | what a hold and a `client_key` are, how a program knows the hold and the call that are its own, and what a second program with the same token may do |
| `ends` | what a program does to `give_up` a request, by the answer that it gets, and what happens when a take and an `end` `meet` |
| `restart` | what the service keeps on its disk, what a restart ends, and what a client may assume of `run` |
| `checks` | the one `order` in which the service judges a request of any route, as rows of `requests`, `when` and `answer`, under the `rule` that the first row that fits gives the answer. `notes` say what no row can |
| `errors` | each error with its `status` and a `description` |
| `values` | the strings that a field may be, each with what it means |
| `shapes` | each shape with its fields, in [the words that say what a value means](#how-a-contract-says-what-a-value-means) |
| `websocket` | `handshake`, `again` and `audio` in sentences. `again` is the one rule for a refused or broken connection, and the close codes and the errors do not repeat it. `messages`, by direction, with the `fields` that stand beside `type`, and an `example` where the fields alone do not show one. `closes`, by code, with the `reason` when it is a fixed name |
| `limits` | each number that the code enforces, as `value`, with what it counts. The close codes say what happens beyond it. The texts of the file name a limit and do not repeat its number |

A kind is `string`, `integer`, `null`, a name in `shapes`, a name in `values`,
`{"one_of": [...]}`, or `{"array": kind}`.

The service's test runs the service against an owner with a fake phone. It
checks that:

- the routes, the errors with their status, the values of `state` and `why`, the
  message types, the close codes with a `reason`, and the limits are the ones in
  the code;
- each route refuses a request without a token, and answers with its status and
  its shape;
- the event stream sends the listed event and its comment line;
- calls bring each value of `state`, `held_by` and `why`, and requests bring
  each error;
- each message has exactly the listed fields, in both directions, and an unknown
  field in a message of a client changes nothing;
- only `end` may come before `start`;
- a second answer after `unknown` gets `unknown` again while the call rings, until
  an event shows that nobody holds it, and a call that rings through a restart
  gets `not_found` until an event shows it;
- no event tells of an answer that the phone refused, and a withdrawn call comes
  back when its number is allowed again;
- a repeated answer and a refused WebSocket do not extend `reopen_seconds`, a
  refused WebSocket still closes the open one, and `not_held` can come while
  `held_by` is `you`;
- a second `end` reaches the phone when the first had no effect, and a stream
  begins with every call, also with more than `unread_events`;
- a client's fault or the end of the call brings each close code;
- a mark, a message, the audio that waits and the marks that wait pass at their
  limit;
- each example has its shape, and each named thing has a `description`.

Beyond these points, the test does not check a `description` or a sentence.

### voice-api.json

The voice program serves this API on a Unix socket to one agent, such as a
plugin of Hermes. The program hears and speaks in a call, and the agent
thinks. The two can come from different builds, because an agent's plugin is
installed on its own. So both say their version when the agent connects, and
the program refuses another one with a sentence for the operator.

`version` counts up from 1 and is one number, because the two sides work
together only when they have the same. `/v1` in the paths stays as it is.

The file describes a cascade, in which one vendor writes down what it hears
and another speaks. The program refuses a realtime model until it can carry
one. That needs one more event and one more route, and changes none that is
here.

### chat-mcp.json

[The chat core's MCP](../docs/design/chat.md#mcp) says how the tools work. This file
lists what an agent reads and sends.

`tools` is the answer of `tools/list` for a client that may send, and
`needs_send` names the tools that every other client does not get. In the same
way, `instructions` holds the text `read` for every client, with the app's name
in place of `{app}`, and `send`, which follows it for a client that may send.

`answers` lists the answers that each tool can give. Each is an object with
the shape of the answer as `kind`, and a `description` that says what an
answer of that shape means. An answer is a JSON object in
the first text of the result, and a picture follows it as an image. The kinds are
those of `chat-api.json`, and a name that `shapes` here does not hold is a shape
of that file. `examples` holds one answer of each shape. `isError` is set on
`not_sent`, and on a refusal, whose text is a sentence and no JSON.

The adapter's test compares the tools and the instructions of both kinds of
client with the file, and checks the shape of each answer and of each example,
and that each answer has a `description`. It calls each tool with an argument
at the `minimum`, the `maximum` or the `minLength` of its input schema, which
gets an answer of a listed shape, and with one beyond it, which is refused
with a sentence. A call without an argument that has a `default` gets the
same answer as with the argument at that default, and another answer with
the argument one above or one below it. The test does not check a
`description`.

### mcp.json

`versions` lists the protocol versions the gateway speaks. A client of a
`modern` version sends the version and its capabilities in the `_meta` of
each request, with no `initialize` and no session, and `server/discover`
names these versions. A client of a `handshake` version opens with
`initialize`, which answers the version it asked for.

`instructions` is the guide for the agent that `server/discover` and
`initialize` both carry. `tools` is the answer of `tools/list` in either
form: each tool's name, its description, and its input schema. An agent
reads the instructions and the descriptions to choose a tool, so they are
part of the file. The gateway's test asks a running gateway for each
and compares it with the file, so a version, a tool, an argument, or a
text that changes on one side alone fails it.

`answers` holds, for each tool, the `text` of the result of a call that
worked. A name in braces in a text stands for a part of it, as `{app}` does
in the instructions of `chat-mcp.json`. `parts` names each part with [the
words that say what a value means](#how-a-contract-says-what-a-value-means).
The kind of a part is `string`, a text within one line, `integer`, a whole
number in digits, or `lines`, one or more lines of text. A part with `text`
in place of `kind` is itself a text of other parts, and a part whose kind is
`{"one_of": [...]}` is one of the parts that it names. An agent reads these
texts as it reads the descriptions, so they are part of the file too. A call
that failed sets `isError`, and its text says why. The file does not list
those texts.

The gateway's test also calls each tool on a fake phone, and checks that:

- each tool has an answer, and each part has a `description`;
- the text of each answer is the `text` of its tool, with a part of the
  listed kind in place of each name;
- the calls bring each part, each value of an `enum`, and each part that a
  `one_of` names, so the file lists no text that the gateway never gives;
- the parts hold what the phone shows: the size of the window and the app in
  front, the lines of the screen, and the name of the screen that a write
  named.

The test does not check a `description`, and it takes digits for a part of
the kind `string`.

## Internal contracts

The owner (Python) and the apps it runs on the phone (Java) are built
separately and talk over a link. Both sides of each link are built from this
repository and ship together. The flake builds the companion and the
uiautomator server as APKs, the NixOS module passes them to the owner, and
the owner puts them on the phone. No client outside this repository reads
these files, and neither side keeps anything for an older peer. A change is
one commit that holds the side that sends, the side that reads, and the file.

| File | What it lists | Checked by |
| --- | --- | --- |
| `companion.json` | the companion link: the commands that start the companion, the longest line, and an example of each kind of line each side sends | `tests/test_contract_companion.py` for the owner, `android/companion/host_check.py` in the flake checks `companion`, `companion-calls` and `companion-dials` for the companion |
| `uiautomator.json` | the uiautomator link: how the owner starts the server and reaches it, and each JSON-RPC method the owner calls with the kinds of its params and its result | `tests/test_contract_uiautomator.py` for the owner, `android/uiautomator/check_contract.py` in the flake check `uiautomator-contract` for the server |

The companion link has a version in `hello` all the same. An owner and a
companion of different versions get no link, so neither side has to read the
lines of another version.

### companion.json

`start` is how the owner starts the companion: `commands` holds the component
of each `am` command, and `extras` the string extras that both take. The token
and the name in the address are placeholders. The owner makes both anew for
each link, and the address is always `localabstract`.

`share` is how the owner starts the screen that sends a share: its component, and
the two string extras. `id` names the `shared` line that answers, and `share` is a
JSON object.

`max_line` is the longest line in bytes, without its newline, that either side
reads. A longer line closes the link.

`heartbeat` holds two numbers of seconds. The owner sends the first `ping` when it
has read `calls`, and then one every `period`. Either side closes a link that brought
no line for `silence`.

`call_grace` is a number of seconds. The companion ends every call of the SIM
that does not only ring once its link to the owner has been down that long. The link
is up from the first `ping` on. A link that ends before one does not start the time
anew.

A `call` line and an entry of `calls` describe a call with the same fields:

- `state` is `ringing`, `dialing`, `active` or `held`, and `ended` on a `call`
  line only. The companion sends a line each time it changes. A call that it first
  sees in a state without one of these names, such as one that Android is
  disconnecting, is `active`.
- `dialed` is true for an outgoing call, and `app` for the call of an app, such as
  a messenger, or of a phone account without a SIM. The owner tells an adapter of no
  app's call. An app's call has a `number` only when the app gives Android a `tel`
  address.
- `explained` is there when the call is on hold. It is false when no other call
  explains the hold any more. The companion sends the `held` line again each
  time it changes.
- `answered` is there in an entry of `calls`. It is true when the companion took an
  `answer` for the call.
- `request` is there on the first call that goes out after a `dial`. It is the
  `request` of that `dial`, which the companion keeps in memory until a call goes out.
  The owner decides whether the call is the one of that `dial`: only while it waits for
  the call, and only when the `number` is the one that it dialed. Any other outgoing
  call is the owner's all the same, and the owner ends it. A call that Android took from
  the companion and gave back has a new ID and no `request`.

`dialing`, `held`, `dialed`, `app` and `explained` came with link version 10 and
versionCode 15 of the companion. An owner of version 9 closes the link at a state
that it does not know, so the version rose. An owner and a companion of different
versions get no link. The owner of version 10 installs its companion at the next
reconcile run. One of version 9 beside this companion stays without a link until it
is new again, because Android refuses a lower versionCode.

`dial` and `request` came with link version 11 and versionCode 17. A companion of
version 10 closes the link at a `dial`, so the version rose again.

versionCode 18 takes no `decline` in an `end` any more, puts no mark into the call
that it places, waits for the first `ping`, and asks for the permission
`ANSWER_PHONE_CALLS`, which the dialer role gives. The lines did not change otherwise,
so the link version stayed.

`piece` and `clear` from the owner, and `stored` and `shared` from the companion,
came with link version 12 and versionCode 19. Since version 13 and versionCode 20
`clear` names the `streams` that go, because the files of several connections are on
the phone at once.

`fetched` came with link version 14 and versionCode 21. The companion sends it once
for each file, when Android has asked it for every byte of the file on behalf of the
app that got the share. The owner reads over a `fetched` whose `stream` is already
cleared, because the app can finish a file that it opened before.

`withdraw` from the owner and `withdrawn` from the companion came with link version 15 and
versionCode 22. The owner sends one when a client takes the phone, unless it knows
that no share may still give a file to an app.

A `dial` has the `number` and the `request`, 32 hex digits. The companion answers
with one `result`. `executed` says that Android took the request and not that a
call exists, so the owner waits for a `call` line with the `request`. A `failed`
result has one of the reasons `not a number`, `not a request`, `no permission`,
`emergency number`, `cannot check the number`, `no SIM`, `no default SIM for calls`,
`busy`, or `refused by Android`.

An `end` declines a call that rings and hangs up any other. The companion refuses
only the `answer` and the `end` of an app's call, with `call of an app`, and those of a
call that is over, with `unknown call`. `executed` says that the companion ends the
call, and it asks Android again until the call is gone. `busy` for a `dial` also says
that Android has a call that it did not hand to the companion.

The companion keeps the `ended` line of a call that ended while the link was down, and
sends it on each new link until a `ping` says that the owner has read it. The owner may
read the same end twice, and it tells the adapters once.

The companion sends `hello`, `keys`, `calls`, `call`, and the `result` of an
`answer`, a `dial` or an `end` in their order, and ahead of every other line that waits. So
they may come between two `piece` lines, and before a `posted` line that is older.

`owner` and `companion` hold example lines, one for each variant of each type
that side sends: a `result` that failed has a `reason` and one that ran has
none, the last `piece` of a stream has `last` and `sha256`. The `version` of
the `hello` example is the link version.

A side passes when the lines it sends have the same shapes as its examples,
no more and no fewer. A shape is the type of the line, the path to an object
inside it, and the names of that object's fields. Lists count each element.
Fields named in `free_form`, such as the extras of a notification, carry any
names and only their own name is checked. Values are not checked.

A side also takes every example the other side sends:

- The owner's test sends the companion's examples to the owner and checks
  that the link stays up and that the owner keeps the file of the ready
  medium.
- The companion's check sends the owner's examples to the companion on the
  emulator and checks that the companion still answers afterwards.

To change a line, change the side that sends it and its example here. The
test of the side that reads it then says whether it still does.

### uiautomator.json

The owner starts `main` with `app_process` and one argument, a name. The
server listens on the socket of that name in the `socket` namespace, prints
`ready` on a line of its own, and answers JSON-RPC 2.0 at `path`.

`services` names the interfaces that `path` serves, upstream's and one of this
repository. `methods` lists each method of them that the owner calls, the kind of
each param, and the kind of the result the owner reads. A `selector` param is
an object with the fields in `selector`, each set through its setter on that
class. An `object` result lists in `fields` the fields the owner reads and the
kind of each, which the server writes from a getter of the result's class.
A `string` param may be null, which Java takes for any object. The owner
sends null as the package of `waitForWindowUpdate`, so that it hears every
window.

The owner's test runs the owner's calls against a fake server and compares
the methods, the kinds of their params, and the fields of each selector with
the file, in both directions. The server answers each method with a result of
the listed kind, an `object` with its `fields`, and the test checks that the
owner reads it.

The server's check reads the APK the flake builds with `dexdump`. Each listed
method needs an overload in one of `services` whose params and result have the listed
kinds, each selector field needs its setter, each field of a result needs a
getter `get<Field>` of the listed kind on the class the method returns, `main`
needs a `main(String...)` that uses `ready` and `path`, and a class beside it
must open the socket.
