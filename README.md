# CANFAR Authentication Gateway

Run one contributed application behind an owner check on port 5000. The gateway launches
a foreground application on a private Unix socket, verifies an ingress assertion for
every HTTP request and WebSocket handshake, and closes the terminal at assertion expiry.
The gateway has no notebook or headless startup hooks.

**Deployment is blocked until the platform confirms a trusted authentication service
and browser origin isolation.** This repository implements the verifier and proxy.
The assertion format below is a proposed interface. No current CANFAR issuer, cookie
delivery, or signing key has been established. Without trust configuration the
launcher exits before starting the application. With configuration but no signed
identity, requests receive 401.

## Where login belongs

1. The trusted front end authenticates the visitor. It can use the CADC login page
   with a validated return target and complete the CADC session check there. Only
   redirect top-level browser navigation. An unauthenticated WebSocket needs an HTTP
   error and a fresh page login. Avoid redirect loops.
2. The front end obtains the authenticated user's canonical POSIX name from an
   authoritative identity service. The session metadata identifies the intended
   owner. Copying the owner into the visitor field would grant access to everyone.
3. The front end strips all user-supplied assertion headers, cookies, authorization
   headers and other credentials before forwarding. It issues a fresh signed assertion
   for the requested session, and forwards it over a protected internal hop. Preserve
   the browser Origin and WebSocket upgrade. Strip the public session prefix once.
4. The gateway checks the signature, audience, issuer, times and exact owner.
   Only a verified request reaches the backend. The browser never needs the assertion,
   and the gateway has no login form, browser cookie store or CADC password handling.

A successful CADC redirect proves that the browser can reach the target. The
[IVOA SSO profile](https://ivoa.net/documents/SSO/20170524/REC-SSOAuthMech-2.0.html)
describes cookie authentication. [Cookie domain rules](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Set-Cookie)
require a separate step to establish a cookie on an unrelated domain. A browser
sending a cookie does not automatically supply an Authorization header.
Ask the platform operator to confirm where identity is validated and what signed
identity, if any, can be forwarded to contributed sessions. No user credentials
or cookie samples are needed.

## Required trust boundary

- Give the terminal an isolated browser origin, or a platform-enforced equivalent.
  Applications under different paths of the same host share a browser origin.
  Another app on that origin could act through an authenticated browser, even with
  an HttpOnly cookie and valid Origin checks. A path prefix and an unguessable
  session ID do not isolate a terminal.
- Only the trusted front end should reach port 5000. Terminate HTTPS/WSS there,
  protect the internal hop and restrict network access. Disable shared caching and
  credential logging. A copied assertion could be replayed until expiry.
- Use platform-controlled environment settings and an immutable public key mount.
  Keep the dedicated signing key solely in the identity service. Synchronize clocks.
  Do not provision a signing key or broad CADC access tokens in contributed images.
- Use a trusted application and container. The proxy and child share the session
  account. The child retains the normal privileges of that account.
  Keep the backend private, with no separate public Service or fallback listener.

## Proposed ingress contract

The following values are illustrative. The gateway never infers its public URL
from client headers, contacts the issuer, or downloads keys.

| Environment variable | Example | Meaning |
| --- | --- | --- |
| `skaha_username` | `alice` | Canonical owner from Skaha |
| `skaha_sessionid` | `abc123` | Session from Skaha |
| `GATEWAY_ORIGIN` | `https://abc123.example.org` | Exact browser origin without trailing slash |
| `GATEWAY_ISSUER` | `https://auth.example.org/ingress` | Exact trusted issuer identifier |
| `GATEWAY_PUBLIC_KEY` | `/run/gateway/issuer.pub` | Read-only PEM RSA public key, at least 2048 bits |

Supply exactly one `X-Canfar-Session-Assertion` header carrying a compact RS256 JWT.
Use a key dedicated to this assertion type. Restart with a new pinned public key
when rotating keys. The verifier requires all five claims.

| Claim | Value |
| --- | --- |
| `iss` | Exactly `GATEWAY_ISSUER` |
| `sub` | The signed-in visitor's canonical login, matched case-sensitively to `skaha_username` |
| `aud` | One string, `GATEWAY_ORIGIN/session/contrib/skaha_sessionid/` with values substituted, including the final slash |
| `iat`, `exp` | Integer Unix seconds with `iat <= now < exp` and at most 900 seconds between issuance and expiry |

For these examples, the audience is `https://abc123.example.org/session/contrib/abc123/`.
The gateway receives `/ws` for the public path `/session/contrib/abc123/ws`.
The deadline also bounds ongoing responses. A connected WebSocket closes with code
1008 at expiry. Reconnect through the front end to reauthenticate. Logout cannot
revoke an already open terminal instantly without additional platform support.
Use short lifetimes appropriate to this risk. A persistent tmux session lets
users reconnect without losing work.

## LSST pilot

The [LSST pilot](integrations/lsst/README.md) layers the gateway over an existing
CANFAR LSST image. Its manual workflow builds and checks an isolated candidate
without publishing an image. This is the preferred route for the first WebTerm test.

## Add to a future image build

In the GitHub container build, provide a reviewed, pinned checkout as a named
BuildKit context using `--build-context gateway=/path/to/canfar_auth_gateway`.
[The Dockerfile fragment](examples/Dockerfile.fragment) installs the locked project
in its own environment without changing the science Python environment.
[The contributed branch example](examples/contributed-ttyd.sh) uses
[ttyd's Unix socket mode](https://github.com/tsl0922/ttyd/blob/1.7.7/README.md) and
tmux. Retain the existing notebook and headless dispatch exactly as it is.
Do not start the previous unprotected ttyd listener alongside this wrapper.

The wrapper runs an argument vector directly. The gateway replaces the literal
argument `{socket}` with a socket path inside a new private directory under /tmp.
It forwards shutdown to the child process group and exits when the child exits.
For an application that only accepts TCP, supply `--app-port 8765` before `--`
and explicitly bind that application to `127.0.0.1:8765`. The gateway cannot
enforce how an arbitrary child binds its sockets. Prefer the Unix socket.

### Supported application behaviour

- Use relative URLs under the stripped prefix. Paths, query strings and bodies
  pass to the application, so credentials must never be placed in URLs.
- HTTP request bodies are limited to 8 MiB. Responses stream. Only a small set
  of content and range headers is passed through. Cookies, redirects, CORS,
  compressed requests and framing are intentionally unsupported.
- Browser requests with an Origin must match the configured origin. WebSockets
  and methods other than GET and HEAD require that Origin. Cross-site resource
  loads are refused. A signed top-level navigation may return from login.
- The proxy supports WebSocket text, binary messages and subprotocol negotiation.
  It does not inspect application messages or shell commands.
- Expect 401 for absent or invalid assertions, 403 for other owners or disallowed
  origins, and 502 for unavailable backends or blocked redirects. Use a TCP startup
  probe if necessary. All application paths require authentication.

## Local checks

Run from the project directory with Python 3.11 or later and uv.

```sh
uv sync --locked
uv run --frozen pytest -q -W error
uv build --wheel
```

The tests create an ephemeral signer in memory and use a mock application on
loopback and a Unix socket. They require no CADC account or running Skaha session.
Before any deployment, test the operator's actual assertion format in an isolated
staging environment with a harmless application. Verify anonymous, wrong-owner and
wrong-session denial, successful owner access, WebSocket expiry and reconnect,
logout behaviour, and the absence of a second reachable application port.
