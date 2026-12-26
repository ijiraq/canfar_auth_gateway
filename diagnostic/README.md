# Contributed session diagnostic

This small image runs only the diagnostic on port 5000. It has no terminal,
proxy backend, identity verifier or user-facing file access. The page indicates
whether three specific header names are present and whether the browser Origin
matches the CANFAR workload host. HTTP results come from the navigation request.
The WebSocket sends one response and closes. No request results are retained.
No credential value is displayed, parsed as a credential, sent onward or logged.

Open the same session URL in a fresh private window and in a signed-in browser.
In the private window, use **Sign in at CADC and return**. Compare the indicators
before and after the return. Only the session ID provided by Skaha is used to
construct the return URL on workloads.canfar.net. The button links directly to
CADC. An absent Origin on a top-level GET is ordinary. Any cookie or authorization
scheme may account for a positive result. This cannot verify a person or their
ownership of a session. Share only the indicator results.

Run the synthetic tests from the repository root with
`uv run --frozen python diagnostic/check.py --local`.
Build with `docker build -f diagnostic/Dockerfile -t local/diagnostic .`
and use `bash diagnostic/check-image.sh local/diagnostic` to check the default
entrypoint as an unprivileged user in an offline, read-only container.

The separate scicon pilot workflow checks out a fixed source revision, tests
the image, pushes a unique tag to lsst/auth-diagnostic and applies only the
Harbor contributed label to that digest. No WebTerm label changes are needed.
After the image appears in `canfar image ls --kind contributed`, launch it
with `canfar create contributed IMAGE --name authcheck`. Close the session
after the browser comparisons with `canfar delete SESSION_ID`.
