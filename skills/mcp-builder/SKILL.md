---
name: mcp-builder
description: Use when building, extending or migrating an MCP (Model Context Protocol) server for an external API, in Python (MCPServer, FastMCP) or TypeScript (MCP SDK v2/v1), or when designing MCP tools or evaluating a server, even if the user only says "MCP tool" or "connect Claude to X".
tier: 2
version: 1.4
license: Apache-2.0
---

# MCP Server Development Guide

## Overview

Create MCP (Model Context Protocol) servers that enable LLMs to interact with external services through well-designed tools. The quality of an MCP server is measured by how well it enables LLMs to accomplish real-world tasks.

## 1. Red Flags (Anti-Rationalization)
**STOP and READ THIS if you are thinking:**
- "I'll skip the evaluation phase because I tested it manually" -> **WRONG**. Manual testing is not reproducible. You **MUST** create evaluations.
- "I'll just list all API endpoints as tools without designing workflows" -> **WRONG**. You **MUST** balance API coverage with usability.
- "I'll use generic tool names like 'get_data'" -> **WRONG**. Tool names **MUST** be specific and descriptive (e.g., `github_list_repos`).
- "The user asked for a Go (or C#, Rust, Java...) server, so this skill does not apply" -> **WRONG**. TypeScript and Python are the recommended stacks and the ones these guides cover, but MCP has official SDKs for other languages (see [Study Framework Documentation](#13-study-framework-documentation)). Tell the user that the guides here are TypeScript and Python, then build in their language from that SDK's own documentation, keeping this skill's tool design, self-check and evaluation rules.
- "I'll run the evaluation now, it is just a test" -> **WRONG**. The harness makes billed Claude API calls and sends every tool result to the API. Run it only at the user's request, and name the cost and the data it sends before starting (see [Safety Boundaries](#23-safety-boundaries)).
- "I'll write the TypeScript server from the `@modelcontextprotocol/sdk` imports I remember" -> **WRONG**. Those are SDK v1. A new server uses v2 (`@modelcontextprotocol/server`); translate v1 samples with the table in the [v2 guide](./references/node_mcp_server_v2.md#v1--v2-at-a-glance).
- "I'll write the Python server with `from mcp.server.fastmcp import FastMCP`" -> **WRONG**. That module does not exist in `mcp` 2.x. A new server uses `MCPServer` from `mcp.server`; translate v1 samples with the table in the [Python v2 guide](./references/python_mcp_server_v2.md#v1--v2-at-a-glance).

---

## 2. Execution Policy

### 2.1 Execution Mode
- **Mode**: `hybrid`
- **Why this mode**: The skill requires both prompting for MCP design and logic generation, as well as iterative execution for testing the built servers.

### 2.2 Script Contract
- **Command(s)**:
  - Depending on the target stack, testing relies on standard runtime commands:
    - TypeScript (SDK v2): `npm run build && npm run smoke` (the self-check script from the [v2 guide](./references/node_mcp_server_v2.md#verify-your-server)); `npx @modelcontextprotocol/inspector node dist/index.js` for manual exploration
    - TypeScript (SDK v1, existing projects): `npm run build`, then a self-check script of the same shape written with the v1 client (`Client` and `StdioClientTransport` from `@modelcontextprotocol/sdk/client/...`)
    - Python (SDK v2): `.venv/bin/python scripts/self_check.py` from the server's project root (the self-check script from the [Python v2 guide](./references/python_mcp_server_v2.md#verify-your-server)); `npx @modelcontextprotocol/inspector .venv/bin/python server.py` for manual exploration
    - Python (SDK v1, existing projects): a self-check script of the same shape written with the v1 client (`ClientSession` and `stdio_client`)
  - Evaluation (Phase 4): `bash <skill>/scripts/install.sh` once, where `<skill>` is this skill's directory. Then, **from the server's project directory** (the harness starts the server there, so `-c` and `-a` resolve against it): `<skill>/scripts/.venv/bin/python <skill>/scripts/evaluation.py eval.xml -t stdio -c .venv/bin/python -a server.py` with `ANTHROPIC_API_KEY` set. The evaluation file goes first; see the [evaluation guide](./references/evaluation.md#running-evaluations)
- **Inputs**: Source code files for the MCP server.
- **Outputs**: Running stdio process or compiled build artifacts.
- **Failure semantics**: Compilation or runtime crashes emit standard error traces.
- **Idempotency**: Ensure builds and tests are re-runnable without side effects.

### 2.3 Safety Boundaries
- **Allowed scope**: Only the localized MCP project directory, plus this skill's own `scripts/.venv`, which `scripts/install.sh` creates for the evaluation harness.
- **Default exclusions**: Modifying global system configurations or installing aggressive global dependencies without prompt.
- **Destructive actions**: Deleting source files or aggressively overwriting non-generated boilerplate must be explicit.
- **Outward-facing actions**: You **MUST** run `scripts/evaluation.py` only when the user asked for the run, and **MUST** say before starting that it makes billed Claude API calls (several per question) and sends every tool result, including data from the user's own systems, to the API. If the user asked only for the evaluation file, write it and ask before running it.

### 2.4 Validation Evidence
- **Local verification**: The build and a self-check script that starts the built server, calls its tools as a client would, and exits non-zero on any failure. The [TypeScript v2](./references/node_mcp_server_v2.md#verify-your-server) and [Python v2](./references/python_mcp_server_v2.md#verify-your-server) guides each have a complete one; for a v1 server, write the same script with that SDK's v1 client (list the tools, call the read-only ones with realistic arguments, check that one invalid input comes back as an error). The MCP Inspector is for manual exploration; it is not evidence.
- **Expected evidence**: Terminal output of the build and of the self-check, ending in exit code 0, showing the tool list and the results of the calls it made.

# Process

## 3. 🚀 High-Level Workflow

Creating a high-quality MCP server involves four main phases:

### Phase 1: Deep Research and Planning

#### 1.1 Understand Modern MCP Design

**API Coverage vs. Workflow Tools:**
Balance comprehensive API endpoint coverage with specialized workflow tools. Workflow tools fit tasks that recur in one shape, while comprehensive coverage gives agents flexibility to compose operations. Performance varies by client—some clients benefit from code execution that combines basic tools, while others work better with higher-level workflows. When uncertain, prioritize comprehensive API coverage.

**Tool Naming and Discoverability:**
Clear, descriptive tool names help agents find the right tools quickly. Use consistent prefixes (e.g., `github_create_issue`, `github_list_repos`) and action-oriented naming.

**Context Management:**
Agents benefit from concise tool descriptions and the ability to filter/paginate results. Design tools that return focused, relevant data. Some clients support code execution, which lets agents filter and process data efficiently.

**Actionable Error Messages:**
Write error messages that guide agents toward a solution with specific suggestions and next steps: the model reads the error text to decide its next call, so "Rate limit exceeded. Wait a minute before retrying" leads to recovery and "Error 429" leads to a guess.

**Remote Servers for Many Users:**
A remote server that people connect to their own clients meets problems that a local server never does. Read the [field notes](./references/remote_clients_field_notes.md) before the design. They are examples from one deployment and are not kept current: for each client that the server must serve (named in the task or agreed with the user), read the client's current documentation and follow its links to the rules that bind the server (how it logs in and registers, its return addresses, how it asks the user, its time limits), then confirm by one run on a test deployment; where a document and a run disagree, the run wins. Treat a note as a lead to check. Four of the notes shape the design:
- Some clients cannot show the server's own question before a destructive call (a client's approval prompt is a different question), and a stateless server cannot ask clients of the 2025 revisions, so plan a confirmation link that any client can pass on ([asking the user](./references/remote_clients_field_notes.md#asking-the-user-before-a-change)).
- Agents fan out calls in parallel, so size your own caps for a burst and absorb a busy refusal of a cap you run; other services' refusals go to the agent ([parallel calls](./references/remote_clients_field_notes.md#agents-call-tools-in-parallel)).
- A person who is not a developer needs one action per client, not a settings file ([connecting a person](./references/remote_clients_field_notes.md#connecting-a-person-who-is-not-a-developer)).
- The metadata's `client_id_metadata_document_supported: true` is a promise: the clients measured with it (VS Code, Codex, Claude Code) registered by their metadata document (CIMD) as soon as they saw it, and after a refusal at the authorization endpoint none fell back to DCR. Say it only while the server accepts the documents of its clients (a list, a guarded fetch, or both), keep DCR for the clients without CIMD, and let an operator turn it off ([CIMD](./references/remote_clients_field_notes.md#client-id-metadata-documents)).

#### 1.2 Study MCP Protocol Documentation

**Navigate the MCP specification:**

Start with the sitemap to find relevant pages: `https://modelcontextprotocol.io/sitemap.xml`

Then fetch specific pages with `.md` suffix for markdown format (e.g., `https://modelcontextprotocol.io/specification/draft.md`).

Key pages to review:
- Specification overview and architecture
- Transport mechanisms (streamable HTTP, stdio)
- Tool, resource, and prompt definitions

#### 1.3 Study Framework Documentation

**Recommended stack:**
- **Language**: TypeScript (high-quality SDK support and good compatibility in many execution environments e.g. MCPB. Plus AI models are good at generating TypeScript code, benefiting from its broad usage, static typing and good linting tools). Python is the other stack these guides cover. For any other language, use its official SDK, listed with tiers at `https://modelcontextprotocol.io/docs/sdk.md` (checked 2026-11-28: Tier 1 C#, Go, Ruby, Rust besides TypeScript and Python; Tier 2 Java; Tier 3 Kotlin, PHP, Swift)
- **Transport**: Streamable HTTP for remote servers, using stateless JSON (simpler to scale and maintain, as opposed to stateful sessions and streaming responses). stdio for local servers.

**Load framework documentation:**

- **MCP Best Practices**: [📋 View Best Practices](./references/mcp_best_practices.md) - Core guidelines

**For TypeScript (Preferred):**

The TypeScript SDK has two major versions. Pick one before writing code:
- **v2** (`@modelcontextprotocol/server`): the current stable release. Use it for new servers.
- **v1** (`@modelcontextprotocol/sdk`): receives bug and security fixes only. Use it only when the project's `package.json` already depends on `@modelcontextprotocol/sdk`, or migrate that project with `npx @modelcontextprotocol/codemod@latest v1-to-v2 .`

If the project already uses v1, tell the user once, in a sentence or two, that v2 (`@modelcontextprotocol/server`) is the current stable release, that v1 receives only bug and security fixes, and that `npx @modelcontextprotocol/codemod@latest v1-to-v2 .` migrates the project. Then continue with v1 unless the user asks to migrate.

Don't mix the two in one project: v1 code samples (imports from `@modelcontextprotocol/sdk/...`) don't apply to v2.

- **TypeScript SDK (v2)**: Use WebFetch to load `https://raw.githubusercontent.com/modelcontextprotocol/typescript-sdk/main/README.md`; the full docs index is `https://ts.sdk.modelcontextprotocol.io/v2/llms.txt`
- [⚡ TypeScript Guide (v2)](./references/node_mcp_server_v2.md) - TypeScript patterns and examples
- For v1 projects only: `https://raw.githubusercontent.com/modelcontextprotocol/typescript-sdk/v1.x/README.md` and the [TypeScript Guide (v1)](./references/node_mcp_server.md)

**For Python:**

The Python SDK (`mcp` on PyPI) also has two major versions. Pick one before writing code:
- **v2** (`mcp>=2`, `MCPServer` from `mcp.server`): the current release. Use it for new servers.
- **v1** (`mcp<2`, `FastMCP` from `mcp.server.fastmcp`): in maintenance (critical and security fixes). Use it only when the project already depends on `mcp<2` or imports `mcp.server.fastmcp`. There is no codemod; the [v2 guide](./references/python_mcp_server_v2.md#migrating-a-v1-server) lists the migration steps.

If the project already uses v1, tell the user once that `mcp` 2.x is the current release, that v1 receives only critical and security fixes, and that the v2 guide lists the migration steps. Then continue with v1 unless the user asks to migrate, and make sure the project pins `mcp<2`: an unbounded `mcp>=1.x` installs 2.x, where `mcp.server.fastmcp` no longer exists.

- **Python SDK (v2)**: Use WebFetch to load `https://raw.githubusercontent.com/modelcontextprotocol/python-sdk/main/README.md`; the full docs index is `https://py.sdk.modelcontextprotocol.io/llms.txt`
- [🐍 Python Guide (v2)](./references/python_mcp_server_v2.md) - Python patterns and examples
- For v1 projects only: `https://raw.githubusercontent.com/modelcontextprotocol/python-sdk/v1.x/README.md` and the [Python Guide (v1)](./references/python_mcp_server.md)

#### 1.4 Plan Your Implementation

**Understand the API:**
Review the service's API documentation to identify key endpoints, authentication requirements, and data models. Use web search and WebFetch as needed.

**Tool Selection:**
Prioritize comprehensive API coverage. List endpoints to implement, starting with the most common operations.

---

### Phase 2: Implementation

#### 2.1 Set Up Project Structure

See language-specific guides for project setup:
- [⚡ TypeScript Guide (v2)](./references/node_mcp_server_v2.md) - Project structure, package.json, tsconfig.json ([v1](./references/node_mcp_server.md) for existing v1 projects)
- [🐍 Python Guide (v2)](./references/python_mcp_server_v2.md) - Module organization, dependencies ([v1](./references/python_mcp_server.md) for existing v1 projects)

#### 2.2 Implement Core Infrastructure

Create shared utilities:
- API client with authentication
- Error handling helpers
- Response formatting (JSON/Markdown)
- Pagination support

#### 2.3 Implement Tools

For each tool:

**Input Schema:**
- Use Zod (TypeScript) or type hints with `Annotated[..., Field(...)]` and Pydantic models (Python)
- Include constraints and clear descriptions
- Add examples in field descriptions

**Output Schema:**
- Declare an output schema for tools whose output is always JSON: `outputSchema` (TypeScript), a Pydantic model return type (Python)
- Return structured data alongside the text: `structuredContent` (TypeScript), `structured_content` (Python)
- Helps clients understand and process tool outputs

**Tool Description:**
- Concise summary of functionality
- Parameter descriptions
- Return type schema

**Implementation:**
- Async/await for I/O operations
- Proper error handling with actionable messages
- Support pagination where applicable
- Return both text content and structured data when using modern SDKs

**Annotations** (TypeScript names; Python v2 spells them `read_only_hint` and so on):
- `readOnlyHint`: true/false
- `destructiveHint`: true/false
- `idempotentHint`: true/false
- `openWorldHint`: true/false

### Phase 3: Review and Test

#### 3.1 Code Quality

Review for:
- No duplicated code (DRY principle)
- Consistent error handling
- Full type coverage
- Clear tool descriptions

#### 3.2 Build and Test

**TypeScript:**
- Run `npm run build` to verify compilation
- Run the self-check script against the built server (v2: the one in the [v2 guide](./references/node_mcp_server_v2.md#verify-your-server); v1: the same script with the v1 client). This is the evidence [Validation Evidence](#24-validation-evidence) asks for
- Explore manually with MCP Inspector: `npx @modelcontextprotocol/inspector node dist/index.js`

**Python** (with the project's own interpreter, `.venv/bin/python`, so the server's `mcp` version is the one that runs):
- Verify syntax: `.venv/bin/python -m py_compile server.py`
- Run the self-check script against the server: `.venv/bin/python scripts/self_check.py` (v2: the one in the [Python v2 guide](./references/python_mcp_server_v2.md#verify-your-server); v1: the same script with the v1 client). This is the evidence [Validation Evidence](#24-validation-evidence) asks for
- Explore manually with MCP Inspector: `npx @modelcontextprotocol/inspector .venv/bin/python server.py`

See language-specific guides for detailed testing approaches and quality checklists.

**A remote server for people:** also run it on a real deployment with each client you document, through the setup a person uses, and ask each client the same evaluation questions. The Inspector and the self-check do not show a client's quirks ([accepting with real clients](./references/remote_clients_field_notes.md#accepting-the-server-with-real-clients)). Ask the user before this step: they run the clients with their own accounts, and every tool result goes to each client's model provider, so use test data.

---

### Phase 4: Create Evaluations

After implementing your MCP server, create comprehensive evaluations to test its effectiveness.

**Load [✅ Evaluation Guide](./references/evaluation.md) for complete evaluation guidelines.**

#### 4.1 Understand Evaluation Purpose

Use evaluations to VERIFY that LLMs effectively use your MCP server to answer realistic, complex questions.

#### 4.2 Create 10 Evaluation Questions

To create effective evaluations, follow the process outlined in the evaluation guide:

1. **Tool Inspection**: List available tools and understand their capabilities
2. **Content Exploration**: Use READ-ONLY operations to explore available data
3. **Question Generation**: Create 10 complex, realistic questions
4. **Answer Verification**: Solve each question yourself to verify answers

#### 4.3 Evaluation Requirements

Ensure each question is:
- **Independent**: Not dependent on other questions
- **Read-only**: Only non-destructive operations required
- **Complex**: Requiring multiple tool calls and deep exploration
- **Realistic**: Based on real use cases humans would care about
- **Verifiable**: Single, clear answer VERIFIED by string comparison
- **Stable**: Answer won't change over time

#### 4.4 Output Format

Create an XML file with this structure; the harness reads only `qa_pair` elements with a `question` and an `answer` child:

```xml
<evaluation>
  <qa_pair><question>...</question><answer>...</answer></qa_pair>
</evaluation>
```

> [!TIP]
> See `examples/evaluation_example.xml` for a complete example.

#### 4.5 Run the Evaluation

Run it only when the user asked for the run, and first say that it makes billed Claude API calls and sends every tool result to the API (see [Safety Boundaries](#23-safety-boundaries)). Install the harness once, then run it **from the server's project directory**, because the harness starts the server there. Put the evaluation file **first**, because `-a`, `-e` and `-H` take the words that follow them:

```bash
bash <skill>/scripts/install.sh      # <skill> is this skill's directory
<skill>/scripts/.venv/bin/python <skill>/scripts/evaluation.py eval.xml -t stdio -c .venv/bin/python -a server.py -o report.md
```

Read the report's per-task feedback and fix the tools it names. Options, transports and what the model sees are in the [evaluation guide](./references/evaluation.md#running-evaluations).

### Rationalization Table
| Agent Excuse | Reality / Counter-Argument |
| :--- | :--- |
| "Evaluations take too long to write" | Debugging without evaluations takes 10x longer. |
| "I checked it with one query and it worked" | One query proves nothing. Robustness requires diverse cases. |
| "The API is simple, I don't need input schemas" | Schemas (Zod in TypeScript, type hints with `Field` constraints in Python) prevent hallucinated arguments and runtime errors. They are mandatory. |
| "The v1 example I remember is close enough" | v2 renamed the packages, the classes and the schema format; v1 code fails to import in a v2 project. Use the v2 guide's translation table. |

---

# Reference Files

## 4. 📚 Documentation Library

Load these resources as needed during development:

### Core MCP Documentation (Load First)
- **MCP Protocol**: Start with sitemap at `https://modelcontextprotocol.io/sitemap.xml`, then fetch specific pages with `.md` suffix
- [📋 MCP Best Practices](./references/mcp_best_practices.md) - Universal MCP guidelines including:
  - Server and tool naming conventions
  - Response format guidelines (JSON vs Markdown)
  - Pagination best practices
  - Transport selection (streamable HTTP vs stdio)
  - Security and error handling standards
- [🛰️ Remote Servers and Real Clients](./references/remote_clients_field_notes.md) - Field notes for a remote server with users, scopes and destructive tools; a measured client fact carries its version and date, any other names its source. They are examples from one deployment, not kept current: read each client's current documentation first:
  - Which clients can show the server's question; a confirmation link for the others
  - Parallel calls, your own caps and busy refusals
  - One-click install links, a token block, the page at the endpoint, the consent page
  - OAuth details clients depend on (registration, `iss`, 503, the refresh window, return addresses); diagnosing a client that does not connect
  - Client ID Metadata Documents: the flag as a promise, an operator's list and a guarded fetch, the address checks, the consent page's domain line, an example of three clients' documents

### SDK Documentation (Load During Phase 1/2)
- **Python SDK (v2)**: Fetch from `https://raw.githubusercontent.com/modelcontextprotocol/python-sdk/main/README.md`; full docs index at `https://py.sdk.modelcontextprotocol.io/llms.txt`
- **Python SDK (v1, existing v1 projects only)**: Fetch from `https://raw.githubusercontent.com/modelcontextprotocol/python-sdk/v1.x/README.md`
- **TypeScript SDK (v2)**: Fetch from `https://raw.githubusercontent.com/modelcontextprotocol/typescript-sdk/main/README.md`; full docs index at `https://ts.sdk.modelcontextprotocol.io/v2/llms.txt`
- **TypeScript SDK (v1, existing v1 projects only)**: Fetch from `https://raw.githubusercontent.com/modelcontextprotocol/typescript-sdk/v1.x/README.md`

### Language-Specific Implementation Guides (Load During Phase 2)
- [🐍 Python Implementation Guide (SDK v2)](./references/python_mcp_server_v2.md) - Complete Python guide for `MCPServer` (`mcp` 2.x) with:
  - Project setup, the server object, and a lifespan-managed API client
  - Tool design: `Annotated`/`Field` schemas, output formats, pagination, `ToolError`
  - A complete example serving stdio and Streamable HTTP
  - Resources, prompts, and the `Context` (progress, elicitation and its transport limits, the deprecated client logging)
  - A self-check script to verify the server
  - A v1 → v2 translation table, migration steps, and a quality checklist

- [🐍 Python Implementation Guide (SDK v1)](./references/python_mcp_server.md) - The equivalent guide for existing `FastMCP` (`mcp<2`) projects

- [⚡ TypeScript Implementation Guide (SDK v2)](./references/node_mcp_server_v2.md) - Complete TypeScript guide for `@modelcontextprotocol/server` with:
  - Project setup and the server factory
  - Tool design: Zod 4 schemas, output formats, pagination, errors
  - A complete example serving stdio and Streamable HTTP, plus bearer auth
  - Resources, prompts, and notifications
  - A self-check script to verify the built server
  - Links to SDK examples for advanced features
  - A v1 → v2 translation table, migration steps, and a quality checklist

- [⚡ TypeScript Implementation Guide (SDK v1)](./references/node_mcp_server.md) - The equivalent guide for existing `@modelcontextprotocol/sdk` projects

### Evaluation Guide (Load During Phase 4)
- [✅ Evaluation Guide](./references/evaluation.md) - Complete evaluation creation guide with:
  - Question creation guidelines
  - Answer verification strategies
  - XML format specifications
  - Example questions and answers
  - Running an evaluation with the provided scripts

---

Derived from `skills/mcp-builder` in [anthropics/skills](https://github.com/anthropics/skills) (Apache-2.0) and modified in this repository; see the repository's `THIRD_PARTY_NOTICES.md`.
