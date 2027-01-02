import assert from "node:assert/strict";
import { test } from "vitest";
import { PermissionDenied, Yantra, YantraError } from "../src/index.ts";

const client = (body: string, status: number, contentType = "application/json") =>
  new Yantra({ url: "http://localhost", fetch: async () =>
    new Response(body, { status, headers: { "content-type": contentType } }) });

for (const [name, body, contentType] of [
  ["null JSON", "null", "application/json"],
  ["truncated JSON", '{"error":', "application/json"],
  ["invalid error envelope", '{"error":{"code":42}}', "application/json"],
  ["invalid error details", '{"error":{"code":"PERMISSION_DENIED","message":"Denied","details":[]}}', "application/json"],
  ["empty JSON response", "", "application/json"],
  ["HTML", "<h1>Bad Gateway</h1>", "text/html"],
] as const) {
  test(`HTTP errors with ${name} keep a stable code and status`, async () => {
    await assert.rejects(client(body, 502, contentType).get("/healthz"), (error: unknown) => {
      assert.ok(error instanceof YantraError);
      assert.equal(error.code, "HTTP_ERROR");
      assert.equal(error.status, 502);
      assert.match(error.message, /502/);
      return true;
    });
  });
}

test("a valid API error still has its typed class, code and details", async () => {
  const body = JSON.stringify({ error: { code: "PERMISSION_DENIED", message: "Not permitted.", details: { role: "viewer" } } });
  await assert.rejects(client(body, 403).get("/healthz"), (error: unknown) => {
    assert.ok(error instanceof PermissionDenied);
    assert.equal(error.code, "PERMISSION_DENIED");
    assert.equal(error.message, "Not permitted.");
    assert.equal(error.status, 403);
    assert.deepEqual(error.details, { role: "viewer" });
    return true;
  });
});

test("a successful JSON response is unchanged", async () => {
  const response = { status: "ok" };
  assert.deepEqual(await client(JSON.stringify(response), 200).get("/healthz"), response);
});
