# Remote MCP Servers and Real Clients: Field Notes

Lessons from building and accepting one remote MCP server (Streamable HTTP, stateless, OAuth 2.1 with dynamic client
registration, per-user scopes, destructive tools) against the clients people use. A client fact marked *measured* was seen
on a real deployment, with the client's version and the date; any other fact names its source. Clients change monthly and
their documents lag behind them, so **re-check a fact before you build on it.**

Read this file when the server is remote and serves people other than its developer: several users, OAuth or tokens,
tools that change data. A local stdio server for one developer needs none of it.

## Contents

- [Asking the user before a change](#asking-the-user-before-a-change)
- [Agents call tools in parallel](#agents-call-tools-in-parallel)
- [Connecting a person who is not a developer](#connecting-a-person-who-is-not-a-developer)
- [OAuth details that clients depend on](#oauth-details-that-clients-depend-on)
- [Wrapping a product's API for many users](#wrapping-a-products-api-for-many-users)
- [Diagnosing a client that does not connect](#diagnosing-a-client-that-does-not-connect)
- [Accepting the server with real clients](#accepting-the-server-with-real-clients)
- [Measured client facts](#measured-client-facts)

## Asking the user before a change

- **Which clients can show the server's question is a fact to measure, not to read.** The revisions differ:
  - 2026-07-28: the server answers `input_required`, and the client repeats the call with the user's answer. Every request
    carries the client's capabilities, so a stateless server knows whether it may ask.
  - 2025 revisions: a form question (`elicitation/create`) is a request from the server to the client, and its answer
    comes back on another HTTP request. A stateless server cannot match the two, and it does not keep the capabilities that
    the client declared in `initialize`.
  - 2025-11-25 also defines URL mode and the error `-32042` (`URLElicitationRequiredError`): an error answer that carries a
    link for the user and needs no session. The server may send it only to a client that declared `elicitation.url`, and in
    the 2025 revisions that declaration comes with `initialize`, which a stateless server does not keep.
  - One client's documents said it could not ask, and its current version did (§ Measured client facts).
- **Give every destructive tool a path that any client can follow.** A tool result that carries a link reaches every
  client, because the agent passes it on as text. It is the idea of URL mode, delivered in a result. Answer with a refusal
  of a fixed code (`confirmation_required`), a link to a confirmation page of the server, and a `next_step` that tells the
  agent to give the user the link and to call again after the user answers. A server may also answer `-32042` to clients
  that declared URL mode.
- **The confirmation page:**
  - only the connection owner's browser session answers, with an exact `Origin` check. A bearer token pasted as a cookie is
    refused, so an agent cannot answer with its own credential;
  - the page proves the owner's session, not a person: an agent that drives the owner's signed-in browser can press the
    button. Accept that only where such an agent could make the same change in the product's own interface;
  - the page is never framed (`frame-ancestors 'none'`). Its id is 128 random bits, and an unknown id answers 404;
  - the question shows what the action will change, computed by the tool. It is kept a short time (10 minutes) and used
    once;
  - the tool computes the facts again on the repeated call. Other facts mean a new question, never the old answer;
  - a repeat before the answer is `confirmation_pending`; after a refusal, `confirmation_declined`. The tool's description
    tells the agent not to repeat a declined action unless the user asks for it again.
- **The open questions are state.** The transport stays stateless, but every instance of the server must read the same
  questions: one instance that keeps them in memory, or a shared store. With memory, a restart loses them and the agent
  gets a new link on its next call.
- **Clients ask on their own too.** A client may ask its own permission before it calls a tool (Codex's
  `default_tools_approval_mode = "writes"`). That question is the client's, and a refusal there never reaches the server:
  the manual says which question is whose.
- **Record where the user agreed.** An audit row written before the change, with the tool, the field names (never the
  values) and `via: client | page`, tells a later reader how each change was confirmed.

## Agents call tools in parallel

- **Expect fan-out.** VS Code's Copilot (1.150.0, measured 2026-12-15) read seven results at once and sent a `tools/list`
  beside every call: fourteen HTTP requests on one connection. Codex (0.177.1, the same day) also read results in
  parallel.
- **The backend's per-user caps then refuse most of the burst.** A product that allows two heavy reads of one user at
  once answered five of Copilot's seven with 429, and five of Codex's reads too. The agent saw errors and the advice to
  wait 30 seconds.
- **Absorb a busy refusal of a cap you run.** When the cap is yours (an edge in front of the product) and its refusal has
  a code that means only "too many at once" (here `server_busy`), repeat a read (GET) after short waits. Cut each wait at
  random to between half and all of it, so that the refused reads do not come back together. Steps of 0.25 to 4 s, 10 to
  21 s in all, covered every burst measured. Then pass the refusal on. Report each wait as progress when the client asks
  for progress.
- **Keep the waits inside the client's time limits.** Claude Code ends a call with no first byte in 60 s and a call with no
  progress in 5 minutes; claude.ai ends any call at 240 s (the clients' limits as recorded in 2026-12, not measured here).
- **Pass every other refusal to the agent.** For a service you do not run, honour its `Retry-After`: wait only when the
  wait fits the client's limit, otherwise return the refusal with the wait in the message. Do not repeat a write (unless
  the backend takes an idempotency key), a POST that only reads but holds the backend for minutes, or a 429 that names a
  quota: those are the backend's limits, and the agent must see them.
- **Size the edge's cap per connection for a burst.** Eight requests at once per token refused part of a fourteen-request
  burst. Sixteen at once, at 120 requests a minute with a burst of 40, passed it. Keep separate caps per address and in
  total.

## Connecting a person who is not a developer

A terminal command or a settings file stops most people. Give each common client one action.

- **One-click install links.** The name `myserver` and the address are the variables:
  - VS Code (measured with 1.150.0, 2026-12-15: the server installed and the login ran):
    `https://vscode.dev/redirect?url=<enc(vscode:mcp/install?<enc({"name":"myserver","type":"http","url":"<address>"})>)>`.
    The JSON, without spaces, is encoded once inside the inner link; then the whole inner link is encoded once more.
  - Claude (measured 2026-12-15: the dialog opened filled in; the connector was not added):
    `https://claude.ai/customize/connectors?modal=add-custom-connector&connectorName=<enc(name)>&connectorUrl=<enc(address)>`.
    The person confirms in the dialog.
  - Grok Build, formerly Cursor (from its documents; not run):
    `cursor://anysphere.cursor-deeplink/mcp/install?name=<enc(name)>&config=<enc(base64(utf8({"url":"<address>"})))>`.
  - Pin each link with a golden-string test: a single missing encoding breaks it silently.
- **A static token block** for a client whose OAuth does not work: one server entry with an `Authorization` header, shaped
  for that client's settings file. Mint the token with a short expiry (days) and the scopes the person ticked; show it
  once and never store it. Give the entry to add to the file, not a whole file: pasted over the old file, it removes the
  person's other servers.
- **Say when the address cannot work.** Cloud clients (Claude, ChatGPT) connect from the internet: an `http` address,
  `localhost`, `.local`, a private or CGNAT range, or a single-label name will not reach the server. Claude's custom
  connectors also need port 443. Show this before the person tries.
- **Show "connected"** when the new connection's first request arrives (poll the person's connections for a last-used
  time), so the person knows the steps worked.
- **A browser at the endpoint.** People paste the server's address into a browser. Answer a `GET` without a token whose
  `Accept` names `text/html` and not `text/event-stream` with a short HTML page: what the address is, the transport, the
  metadata address and a link to the setup page. Keep the status 401 and the same `WWW-Authenticate`, and send
  `Vary: Accept`, so that no cache gives the page to a client or the JSON to a browser. Every other request gets the same
  bytes as before. Put nothing of the request into the page.
- **The consent page: one box per scope, each with a plain sentence** of what it allows and what the server asks before
  acting. This server kept boxes rather than presets, because a preset hides what each right allows, and a person who
  cannot tell what a box does is likely to tick all of them.

## OAuth details that clients depend on

- **Registration.** 2026-07-28 deprecates dynamic client registration (DCR, RFC 7591) in favour of Client ID Metadata
  Documents (CIMD): the client's id is the address of its metadata, which the authorization server fetches. The clients
  measured here registered by DCR on a server that offered DCR alone. A new server offers CIMD and keeps DCR for older
  clients; CIMD's fetch of an address that an anonymous request names is an outgoing request to guard (SSRF). A DCR client
  of 2026-07-28 sends `application_type`.
- **Name the server in every authorization answer.** Send `iss` (RFC 9207) in authorization responses, error responses
  included, and advertise `authorization_response_iss_parameter_supported`. 2026-07-28 makes it a SHOULD and expects a
  MUST. By its documents, ChatGPT gives a stable return address only to a server that sends `iss`.
- **A backend that does not answer is not a bad token.** When the server cannot check a token or rotate a refresh token
  because the backend does not answer, answer 503 with `Retry-After`, never 401 at the endpoint or `invalid_grant` at the
  token endpoint. Clients drop their tokens on those, and the person has to log in again.
  - The exchange of an authorization code is the exception. A code is used once, and a repeated code ends the connection,
    as OAuth 2.1 asks. Say that the login must start again, and give no `Retry-After`.
  - This is the HTTP layer only. A tool call whose token was checked and whose backend then fails answers a result with
    `isError: true` and a message.
- **A lost refresh answer looks like a reuse.** A laptop that sleeps in the middle of a refresh repeats it. Accept a
  repeated refresh token for a short window after its rotation (60 s) and answer the same pair; refuse it after the window
  and end the connection. The price: within the window a stolen refresh token gets the same pair unnoticed, so keep the
  window short. Store the rotation's time with the token, where every instance of the server reads it.
- **Admit return addresses by list, plus loopback.**
  - Loopback: `http://127.0.0.1`, `http://[::1]` and `http://localhost`, with any port. RFC 8252 asks for any port on the
    IP literals (§ 7.3) and advises clients against `localhost` (§ 8.3), but clients use it (Grok Build's desktop app
    returns to `http://localhost:8787/callback`), so admit it too. The path must match; only the port may differ.
  - Web clients and apps return to their own addresses, which are admitted by name: Claude's page, ChatGPT's page, VS Code
    for the web, and an app's own scheme such as Cursor's `cursor://anysphere.cursor-mcp/oauth/callback` (RFC 8252
    § 7.1).
  - With a free address a link could carry a code to a foreign site. A client may send several addresses in one
    registration: keep the admitted ones, and refuse the registration when none is left.
- **Show the client's name with care:** anybody registers any name. Cut it, refuse control characters and text-direction
  marks, and mark it as unverified on the consent page.

## Wrapping a product's API for many users

- **Act as the user, never as the server, and never with the client's token.** The access token that the client sends is
  for your server alone, and the specification forbids passing it on to the backend. Call the product with a credential of
  that user that your server holds (made when the user consents), with the user's own rights.
- **Key the product's rate caps by user.** Send the user's id as the cap key on a path that only your server reaches (an
  inner port), and let the edge trust that header there alone; elsewhere the key is the caller's address. One agent then
  takes no place from another user, and nobody outside sets a key of their own.
- **A write without an answer is not repeated.** Return `outcome_unknown` with a next step that names the read that
  tells whether it happened.
- **A tool's description states the rights it needs, and a test compares that sentence with the rights of the routes
  the tool calls.** A wrong sentence made one agent skip a tool it had.
- **Keep secrets out of the conversation.** What an agent sends and reads ends in the client's transcript and in the model
  provider's logs. So do not take a key as a tool argument; hide values under secret names in answers (keep the name, show
  `[hidden]`); strip the product's token formats from every answer.

## Diagnosing a client that does not connect

- **Read the server's and the edge's access logs by `User-Agent` first.** The edge logs only what reaches it. No request
  from the client puts the fault between the client and the edge: the client's machine, a proxy, DNS or TLS.
- **A system proxy.** Codex Desktop 26.1212 (measured 2026-12-15) sent every request, `localhost` included, through the
  macOS system proxy and ignored the proxy's exceptions. Its log said `OAuth metadata discovery failed: HTTP transport
  error`; the proxy closed the connection without an answer. `NO_PROXY=localhost,127.0.0.1,::1` in the client's
  environment fixed it.
- **The agent inside the client improvises.** When its server failed, it probed the address with `curl`, which does not
  use the system proxy and got answers, concluded that the login was broken, and tried a CLI flag with a wrong value
  (`--oauth-client-registration DCR`; the flag takes lowercase values). Trust the logs, not the agent's story.
- **An `aborted` line is not always an error.** Antigravity keeps a protocol request open per connection and closes it at
  the next connection.

## Accepting the server with real clients

- **Run every client you document on a real deployment**, through the same setup a person uses (the setup page, the link,
  the token block), and ask each the same questions from your evaluation. Record the client's version and the date.
  - Ask the user first. They run the clients with their own accounts, and every tool result goes to the client's model
    provider, so use test data.
- **A check reads the result field, not the absence of an error.** A driver that checked only for an error passed a
  visibility change that the product had refused for the one object: the answer had no error at the top, and the object's
  own result read `changed: false` with an error code. The second run read each object's `changed`.
- **Search the answers and the logs for secrets** after the acceptance: the deployment's keys, every token the
  acceptance minted, and the token prefix. Print counts, never values.
- **Keep the fixtures listed** (users, tokens, objects) and remove them at the end. Revoke the people's test connections
  with their consent.

## Measured client facts

As of 2026-12-15, against one stateless Streamable HTTP server. A row marked "not run" comes from the client's documents
or release. Re-check before relying on any row.

| Client | Version | Login | Shows the server's question | Notes |
| --- | --- | --- | --- | --- |
| VS Code (Copilot) | 1.150.0 | OAuth through the install link | yes, in the chat (2026-07-28) | its documents said no; sends `tools/list` beside each call; read seven results at once |
| Codex Desktop | 26.1212; CLI 0.177.1, 0.178.0-alpha.5 | OAuth, loopback | no: 2025-11-25 through `initialize` | asks its own approval for writes; reads results in parallel; goes through the system proxy (above) |
| Antigravity | 2.40.1, 2.41.1 | static token in `headers` | yes (2026-07-28) | registers by OAuth but never opens the authorization page; keeps one request open |
| Claude Code | 2.1.332 | — | 2026-07-28, by its release | not run against this server; its time limits are above |
| Claude (claude.ai) | — | OAuth, its own return page | by Anthropic's documents | not run: needs an address reachable from the internet on 443; the install link opened its dialog |
| ChatGPT | — | OAuth, `https://chatgpt.com/connector_platform_oauth_redirect` | — | not run; needs a reachable address, an admitted return page and `iss` |
| Grok Build (formerly Cursor) | — | OAuth, `http://localhost:8787/callback` on the desktop | its documents say yes; users report it hanging | not run; its documents state no limit of 40 tools |
