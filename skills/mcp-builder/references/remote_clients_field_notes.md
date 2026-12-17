# Remote MCP Servers and Real Clients: Field Notes

Lessons from building and accepting one remote MCP server (Streamable HTTP, stateless, OAuth 2.1 with dynamic client
registration and Client ID Metadata Documents, per-user scopes, destructive tools) against the clients people use. A client
fact marked *measured* was seen on a real deployment, with the client's version and the date; any other fact names its
source.

**These notes are examples from one deployment, not a current record, and nobody keeps them in step with the clients.**
For each client that the server must serve (a harness: an IDE, a CLI agent, a chat app; named in the task or agreed with
the user), read the client's current documentation before you design or configure for it, and follow its links to the
rules that bind the server: how it logs in and registers, which return addresses it uses, how it asks the user, its time
limits. Read what the client publishes (its metadata document) at the time of the task. Then confirm by one run on a test
deployment: clients change monthly and their documents lag behind them, so where a document and a run disagree, the run
wins. Treat a fact here as a lead to check, never as data to copy.

Read this file when the server is remote and serves people other than its developer: several users, OAuth or tokens,
tools that change data. A local stdio server for one developer needs none of it.

## Contents

- [Asking the user before a change](#asking-the-user-before-a-change)
- [Agents call tools in parallel](#agents-call-tools-in-parallel)
- [Connecting a person who is not a developer](#connecting-a-person-who-is-not-a-developer)
- [OAuth details that clients depend on](#oauth-details-that-clients-depend-on)
- [Client ID Metadata Documents](#client-id-metadata-documents)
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
  Documents (CIMD): the client's id is the address of its metadata document. Keep DCR for clients that lack CIMD; a DCR
  client of 2026-07-28 sends `application_type`. Advertising CIMD binds the server: read
  [Client ID Metadata Documents](#client-id-metadata-documents) before you do.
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

## Client ID Metadata Documents

With CIMD the client sends the https address of a JSON document as its `client_id`; the document names the client and its
return addresses. The rules are in MCP 2026-07-28 (client registration and its security considerations) and in the IETF
draft `draft-ietf-oauth-client-id-metadata-document`: read their current versions at the time of the task. The server that
these notes come from added CIMD to an existing DCR server (2026-12-16 and 2026-12-17) and departed from the specification
on purpose in four places (below).

- **The metadata's flag is a promise.** A client that supports CIMD uses it as soon as the server's metadata says
  `client_id_metadata_document_supported: true`. Measured on 2026-12-16, against a server that answered a document's
  address with a 400 at the authorization endpoint (the browser showed it; nothing reached the client's return address):
  VS Code 1.151.0, Codex 0.178.0-alpha.5 and Claude Code 2.1.332 sent no registration and opened the authorization with
  their document's address; after the 400 none fell back to DCR, and VS Code sent nothing more. A refusal sent to the
  client's return address was not measured. Claude Code 2.1.348 took CIMD the same way on 2026-12-17. With the flag
  absent, VS Code 1.150.0 and Codex 0.178.0-alpha.5 registered by DCR (2026-12-15), and so did VS Code 1.151.0
  (2026-12-17). Hence:
  - say the flag only while the server accepts the documents of the clients it serves; a flag that the server cannot
    honour locks those clients out;
  - make acceptance a switch that an operator can turn back, for example `off` (no flag, DCR alone), `list` and `fetch`
    (below);
  - decide what the switch does to the connections that exist. The measured server ends none (its refresh reads only a
    hash of the `client_id`), so an operator who turns CIMD off, or removes a client from the list, because the client is
    no longer trusted must also revoke that client's connections;
  - keep DCR in every mode for the clients that lack CIMD;
  - before the flag goes on, check each client of the task in its current documentation, then by one login on a test
    deployment with the flag on.
- **Two ways to accept a document; they combine.**
  - A list that an operator keeps: each known document stored with its address and checked when the server starts. A
    client on it causes no outgoing request.
  - A fetch of a document off the list, under the guards below. With the list first and the fetch for the rest, a known
    client still causes no request.
  - A listed document goes stale when the client changes it: the login then fails on the return address until the
    operator replaces the entry, and because the list is read first, a stale entry wins over the fetch. Read each listed
    document again when you deploy, and let a refusal of a listed client name the entry in the log.
  - With the list alone and the flag on, a CIMD client off the list cannot log in. Its refusal page names the ways out:
    the operator adds it to the list, turns on the fetch or turns CIMD off, or the person connects it with a static token.
- **What the specification requires, and where the measured server departed from it.** Required: the document is JSON
  with `client_id`, `client_name` and `redirect_uris`; its `client_id` equals the address it came from; the request's
  `redirect_uri` is one of the document's addresses. The four departures, each on purpose:
  - the list (the specification says the server SHOULD fetch);
  - no cache (it says SHOULD cache by the HTTP headers; the draft makes caching a MAY): logins are rare;
  - an address with a query or a port refused (the draft says SHOULD NOT for a query and allows a port);
  - a loopback return address matched on any port, as RFC 8252 § 7.3 asks (the draft asks for an exact match): Codex and
    Claude Code list loopback addresses without a port and listen on a new port each time.
- **The address is the client's identity.** Refuse, before anything else, an address that is not canonical, so that one
  client has one address: not https; not ASCII (a look-alike domain, with a Cyrillic letter that looks like a Latin one,
  would reach the consent page); longer than a cap (512 characters); different from its own parse; an IP literal; a host
  without a dot or with a trailing dot; a port; user info; a `?` or a `#` anywhere in the raw string (an empty query
  survives the parse); a path of `/`.
- **Then check the document:** its `client_id` equals the address character for character; `client_name` passes the name
  rule above; one to ten return addresses of at most 512 characters; no client secret (`token_endpoint_auth_method` absent
  or `none`); `authorization_code` among its grant types and `code` among its response types, when it lists them. The
  request's `redirect_uri` must be one of the document's addresses (any port on a loopback address) and one that the
  server's own list admits.
- **A refusal before the return address is checked** goes to a page of the server with a code alone, never to the
  request's `redirect_uri`, and the page shows nothing of the request.
- **The fetch is an outgoing request to an address that someone else chose (SSRF).** What the measured server did:
  - fetch only after the person signed in, when the consent page reads the request, so that no anonymous request makes the
    server fetch. A link that a signed-in person opens still makes one fetch with no click; the caps and the address rules
    bound it, and the link's author learns only the server's outgoing address;
  - fetch in a separate small container, the only member of a network with a way out; the authorization server keeps none,
    checks the document itself, and caps the fetcher's answer too (64 KB, 8 s), so a compromised fetcher cannot fill its
    memory;
  - one lookup, IPv4 alone, on an IPv4-only network. Refuse the host when any answer lies in the IANA special-purpose
    registries or in a network the fetcher is attached to. Use a maintained classifier (ipaddr.js `range() === 'unicast'`,
    Python `ipaddress.ip_address(a).is_global`), never a hand-written list, which misses ranges such as CGNAT,
    `0.0.0.0/8` or `240.0.0.0/4`. If you admit IPv6, refuse IPv4-mapped and IPv4-translated addresses, NAT64, 6to4 and
    Teredo too: a proxying resolver answered an IPv4-translated IPv6 address beside each IPv4 one;
  - connect to the address that was checked and never resolve the name again: TLS verified by the host name, no proxy
    read from the environment. HTTP clients undo this silently: Node 24 ignores `createConnection` beside `agent: false`
    and dials the name itself, so the measured server gave each request an agent that owns its one checked socket;
  - port 443; no redirect (another address is another client); `Accept-Encoding: identity` and a refusal of any other
    `Content-Encoding`, so that the size cap counts the bytes that the parser reads; a JSON `Content-Type`; caps on the
    size (5 KB) and the time (3 s to connect, 5 s in all); caps on fetches at once, for one host per minute and in all
    per minute; no cache;
  - every time cap destroys its socket. Node's TLS client has no handshake timeout, and a review found that a host that
    accepts TCP and never answers left one open socket per fetch (40 of 40) until an abort signal ended the connection at
    the connect time and at the deadline;
  - two answers, shown to the person on the consent page and never sent to the client: a refused document (one code for
    every cause, so that nobody learns how a name resolves; the cause goes to the log), and a fetch that is busy or does not
    answer, which says to try again in a minute (`Retry-After`).
- **The fetcher still reaches whatever its network reaches.** Its code refuses private addresses, but a compromised fetcher
  reaches the internet and every port that the host binds to all its addresses (`0.0.0.0`), at each of them (measured:
  the database, the admin pages, ssh; ports bound to `127.0.0.1` were refused). Measure that from a throwaway container
  that shares the fetcher's network namespace, and filter the network's subnet in the host's firewall where it matters.
- **A developer's machine may answer DNS with a fake range.** A local proxy that answers every name with `198.18.0.0/15`
  (the benchmarking range) makes the address check refuse every host. A switch that admits that range lets a test
  deployment work, but with it on the check is void: the proxy resolves the real address, private or not. Keep the switch
  off by default and make the deploy tool refuse it outside a test deployment.
- **Name the client by its domain on the consent page.** HTTPS proves the document's domain; `client_name` is the client's
  own word. Show the domain beside the name and mark the name as unverified. When the return address is a loopback
  address, warn that the server checked the client's description on its site and not the program on this computer:
  any local program can send a known client's address (MCP 2026-07-28, Localhost Redirect URI Risks).
- **Log the kind of registration** on each authorization line (`cimd:<host>` or `dcr`), never the document's path or query:
  it tells which way a client registered without the edge's log.
- **Test the guards.**
  - In unit tests, inject the resolver and the connector and count the connections. Include a resolver that answers a
    public address first and a private one on a second call, so that a second lookup fails the test.
  - On a deployment, map two names to a link-local and a loopback address in the fetcher's hosts file (for example a
    compose `extra_hosts` override; the resolver must read the hosts file), log in with them, and read the fetcher's log
    for a refusal before any connection.
- **Example: three documents as measured on 2026-12-16.** They show the shape only; each client may change its address
  and its return addresses in any release, so read the document and the client's documentation at the time of the task.

  | Client | Document address | Return addresses in the document |
  | --- | --- | --- |
  | VS Code 1.151.0 | `https://vscode.dev/oauth/client-metadata.json` | `http://127.0.0.1:33418/` (one fixed port), `https://vscode.dev/redirect` |
  | Codex 0.178.0-alpha.5 | `https://chatgpt.com/oauth/codex/client.json` | `http://127.0.0.1/callback`, `http://localhost/callback` (no port: any) |
  | Claude Code 2.1.332 | `https://claude.ai/oauth/claude-code-client-metadata` | `http://localhost/callback`, `http://127.0.0.1/callback` (no port: any) |

  Codex chooses with its CLI flag `--oauth-client-registration`, whose help lists `AUTO`, `CIMD` and `DCR` (0.178.0-alpha.5,
  2026-12-17; the values are taken in lower case, see § Diagnosing). Without the flag Codex took CIMD; with `dcr` it
  registered by DCR although the server said the flag (2026-12-17).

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
- **The agent may choose the registration itself.** Asked to connect, Codex's agent (0.178.0-alpha.5, 2026-12-17)
  proposed and ran `codex mcp login … --oauth-client-registration dcr`, although Codex took CIMD without the flag. Read the
  edge log for a request to the registration endpoint (the metadata's `registration_endpoint`) before you conclude how a
  client registers.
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
- **A client keeps its tokens across a change of the server's login.** When a change of how clients register (DCR, CIMD
  by a list, CIMD by a fetch) ends no connection, as on the measured server, a client only refreshes. Before each mode,
  remove the server from the client (its logout, its sign-out of the server's account, or removing and adding the server
  again) so that the client logs in from nothing.

## Measured client facts

As of 2026-12-17, against one stateless Streamable HTTP server. A row marked "not run" comes from the client's documents
or release. Each row is an example of one day: read the client's current documentation before relying on it (top of this
file).

| Client | Version | Login | Shows the server's question | Notes |
| --- | --- | --- | --- | --- |
| VS Code (Copilot) | 1.150.0, 1.151.0 | OAuth through the install link (1.150.0); CIMD when the server says the flag, otherwise DCR (1.151.0) | yes, in the chat, 2026-07-28 (1.150.0) | its documents said no; sends `tools/list` beside each call and read seven results at once (1.150.0) |
| Codex Desktop | 26.1212; CLI 0.177.1, 0.178.0-alpha.5 | OAuth, loopback; CIMD when the server says the flag, otherwise DCR; DCR with the flag too when its CLI flag says `dcr` (0.178.0-alpha.5) | no: 2025-11-25 through `initialize` | asks its own approval for writes; reads results in parallel; goes through the system proxy (above) |
| Antigravity | 2.40.1, 2.41.1 | static token in `headers` | yes (2026-07-28) | registers by OAuth but never opens the authorization page; keeps one request open |
| Claude Code | 2.1.332, 2.1.348 | OAuth, loopback, CIMD (2.1.348: from the server's list and through its fetch) | 2026-07-28, by its release | 2.1.348 logged in and answered one evaluation question through two models on one connection; its time limits are above |
| Claude (claude.ai) | — | OAuth, its own return page | by Anthropic's documents | not run: needs an address reachable from the internet on 443; the install link opened its dialog |
| ChatGPT | — | OAuth, `https://chatgpt.com/connector_platform_oauth_redirect` | — | not run; needs a reachable address, an admitted return page and `iss` |
| Grok Build (formerly Cursor) | — | OAuth, `http://localhost:8787/callback` on the desktop | its documents say yes; users report it hanging | not run; its documents state no limit of 40 tools |
