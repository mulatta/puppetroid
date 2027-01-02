# The gateway

`puppetroid-owner gateway` opens the one network port of the persons and agents with a token. It
passes each request with its token to the owner over
[the client socket](owner.md#the-client-socket), and the answer back. The owner checks
the token and the right, and gives the phone its turn. The gateway decides nothing.

| Path | What comes in | Described in |
| --- | --- | --- |
| `/v1/ops` | One op of the owner. The answer is the owner's lines. [The client `puppetroid`](cli.md#the-client) sends each of its commands here | [The API of the gateway](../reference/gateway-api.md) |
| `/mcp` | MCP. Each tool call becomes one op | [MCP through the gateway](mcp.md) |

The host turns it on with [`puppetroid.gateway.enable`](../reference/options.md) and names
its clients in `puppetroid.clients`:

```nix
puppetroid.gateway.enable = true;
puppetroid.clients.agent = {
  device = "phone1";
  apps = [ "com.example.shop" ];
  tokenHash = "sha256:<hex>";
};
```

## What it keeps

Nothing. For each request the gateway opens one connection to the owner, says `hello` with
the token, sends the op, and closes the connection after the answer. It has no table of
tokens, screens or rights, and no list of the ops. So a token that the host takes away
opens nothing at the next request, and a new op or a new field passes through a gateway that
does not know it. The names and the numbers that an agent sees on a screen
[are the owner's](owner.md#the-screens-of-a-client), and they hold after the gateway started
again.

The price is one `hello` for each request, with its record in the audit.

## What it checks

The gateway checks the form of a request before it asks the owner:

- One `Content-Length`, no `Transfer-Encoding`, and at most 262144 bytes. An unclear end
  closes the connection, so that no part of a body is read as the next request.
- No `Origin`. A browser sends that header for a web page, so no page reaches the gateway.
- A bearer token in the header `Authorization`. The gateway looks for a token nowhere else.
- For `/v1/ops`, a body that is a JSON object. The gateway passes it on as it came, and the
  lines of the owner too.

A token is in no log line and in no error. The gateway logs no request. Python's HTTP server
writes its own errors into a page and a broken request into the log. The gateway answers the
first with a status alone, and logs only the kind of the second.

## A client that goes away

While an op runs, the gateway waits for the owner and for the end of the client's
connection. When the client closes it, the gateway closes the one to the owner. The owner
then drops an op that waits for its turn, and lets an op that has begun go on. So a
command that a person gave up does not run minutes later. A client whose network is gone
says no goodbye. The gateway asks a silent connection for a sign of life and takes it for
closed after a minute without one.

The gateway sends the status 200 when the owner knows the token, and then the op. A client
that waits for a long time therefore knows that the owner has its op. When the owner or the
gateway stops, the body ends without an answer, and the client does not know what became of
the op.

## Who can do what from the gateway

The gateway runs as the user `puppetroid-gateway`, in the sandbox of the adapters, as
`puppetroid-gateway.service`. Only this user opens `client.sock`. It opens neither
`owner.sock`, nor the adb socket, nor the files of the audit. Whoever takes over the gateway
gets the tokens that pass while they are in it, and no more than what these tokens allow.
The service needs no state, and it starts and stops apart from the owner. While the owner
is away, nobody can check a token, so both paths answer 503 and nothing more, also to a
request for the list of the tools.

The port has no TLS. It is on loopback until the host names another address, and that
address is to be one of a VPN.

## Decisions

- **The lines of the owner, and no API of its own.** An answer in one JSON object would
  make the gateway keep each event of `audit.find` until the end, and a status for each
  refusal would be a second list of the owner's reasons.
- **A connection for each request.** A connection that stays would belong to a client, and
  the gateway would have to end it when the owner takes a right away.
  A request took 0.29 ms with a new connection and 0.10 ms with one that stays, as the
  median of 500 on loopback with a stand-in for the owner. In front of a real owner, the
  gateway added 1.5 ms to a `screen.read` of 4.2 ms, also as the median of 500. Of these,
  1.4 ms are `hello`, which waits until the audit is on the disk. The phone was a fake one
  that answers at once.
- **No wait for an acknowledgement.** The gateway writes an answer in several pieces. With
  Nagle's algorithm, the last piece waited for the client to acknowledge the one before,
  and a request on a connection that stays took 40 ms more.
- **The standard library.** The gateway has no dependency, as the owner has none.
