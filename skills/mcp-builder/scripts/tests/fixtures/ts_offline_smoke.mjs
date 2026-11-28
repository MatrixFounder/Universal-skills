// Offline self-check for the TypeScript v2 guide's complete example.
//
// The guide's own scripts/smoke.ts calls the (fictional) Example API, so it can
// only be type-checked here. This script checks everything that needs no
// upstream: the advertised tools and schemas, input validation, and that an
// unreachable upstream comes back as a readable tool error.
import { strict as assert } from "node:assert";
import { Client } from "@modelcontextprotocol/client";
import { getDefaultEnvironment, StdioClientTransport } from "@modelcontextprotocol/client/stdio";

const client = new Client({ name: "offline-smoke", version: "1.0.0" });
await client.connect(new StdioClientTransport({
  command: "node",
  args: ["dist/index.js"],
  env: { ...getDefaultEnvironment(), EXAMPLE_API_KEY: "offline" },
}));

const { tools } = await client.listTools();
assert.deepEqual(tools.map(t => t.name).sort(), ["example_get_user", "example_search_users"]);
const search = tools.find(t => t.name === "example_search_users");
assert.equal(search.inputSchema.properties.query.description, "Text to match against user names and emails");
assert.equal(search.annotations.readOnlyHint, true);
assert.ok(tools.find(t => t.name === "example_get_user").outputSchema, "example_get_user advertises an outputSchema");

const invalid = await client.callTool({ name: "example_search_users", arguments: { query: "j" } });
assert.equal(invalid.isError, true, "a one-character query must be rejected");
assert.match(invalid.content[0].text, /Input validation error/);

// check_ts_guide.sh points API_BASE_URL at a closed local port: the tool must fail
// with a message that says what happened and what to do, not a bare "fetch failed".
const unreachable = await client.callTool({ name: "example_search_users", arguments: { query: "john" } });
assert.equal(unreachable.isError, true);
assert.match(unreachable.content[0].text,
  /^Could not reach the Example API at http:\/\/127\.0\.0\.1:\d+\/v1 \(ECONNREFUSED\)\. Check the network connection/);

await client.close();
console.error("ts offline smoke passed");
