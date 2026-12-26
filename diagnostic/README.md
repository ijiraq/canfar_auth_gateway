# Contributed session identity diagnostic

This image serves a diagnostic page on port 5000. It does not open a shell or
grant access to any backend. It checks HTTP navigation and the WebSocket
handshake separately. The socket sends a single result and closes.

| Identity verified | Matches skaha_username | Interpretation |
| --- | --- | --- |
| Unavailable | Unchecked | Skaha owner or trusted verifier settings are missing or unusable. |
| No | Unchecked | No valid, current assertion was received for this session. |
| Yes | No | The issuer verified a different account. |
| Yes | Yes | The verified login exactly matches the Skaha session owner. |

**For live verification**, the trusted front end must authenticate the browser
with CADC and provide a signed session assertion on each request, following the
[gateway identity contract](../README.md#proposed-ingress-contract). The image
uses the gateway's verifier directly. Skaha supplies `skaha_username` and
`skaha_sessionid`. The deployment supplies `GATEWAY_ISSUER` and
`GATEWAY_PUBLIC_KEY` pointing to a read-only public key. The expected browser
origin is `https://workloads.canfar.net`. No test keys are installed.

The CADC redirect alone cannot provide the signed assertion. The diagnostic
checks the presence of Cookie and Authorization headers without reading their
values. It accepts no unsigned username claims. It displays no account names,
tokens or cookie values, keeps no request history and disables application logs.

Compare a fresh private window with a signed-in browser. Use **Sign in at CADC
and return** in the private window. An absent Origin on a page load is common.
With no configured issuer both columns will stay unavailable even if a cookie
appears. If an issuer is configured, also test a different user and a fresh
navigation after logout.

## Tests and deployment

Run `uv run --frozen python diagnostic/check.py --local` from the project root.
Build with `docker build -f diagnostic/Dockerfile -t local/diagnostic .` and
use `bash diagnostic/check-image.sh local/diagnostic` to run the unprivileged,
offline tests. They exercise the default unconfigured service and start a
second loopback instance with a temporary public key. A synthetic issuer
tests owner and other-user decisions, invalid assertions, expiry and logout.

The scicon pilot workflow tests and pushes a unique tag to lsst/auth-diagnostic.
The Harbor contributed label requires a label-capable robot or a project
maintainer. After the image appears in `canfar image ls --kind contributed`,
launch with `canfar create contributed IMAGE --name authcheck`.
Close the test with `canfar delete SESSION_ID`.
