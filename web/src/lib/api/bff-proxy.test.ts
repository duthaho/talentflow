import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { describe, expect, it, vi } from "vitest";

import { createBffProxy } from "./bff-proxy";

function proxy(token: string | undefined, fetchImpl = vi.fn(async () => new Response("{}", { status: 200 }))) {
  return { forward: createBffProxy({ apiBaseUrl: "http://api:8000", appOrigin: "http://web", accessToken: async () => token, fetch: fetchImpl as never }), fetchImpl };
}

describe("BFF proxy", () => {
  it("sends the actual buffered multipart Content-Length to the staff API", async () => {
    let receivedLength: string | undefined;
    let receivedEncoding: string | undefined;
    let receivedBytes = 0;
    const server = createServer(async (request, response) => {
      receivedLength = request.headers["content-length"];
      receivedEncoding = request.headers["transfer-encoding"];
      for await (const chunk of request) receivedBytes += chunk.length;
      response.writeHead(201, { "content-type": "application/json" });
      response.end("{}");
    });
    await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
    try {
      const { port } = server.address() as AddressInfo;
      const forward = createBffProxy({
        apiBaseUrl: `http://127.0.0.1:${port}`,
        appOrigin: "http://web",
        accessToken: async () => "token",
      });
      const form = new FormData();
      form.set("document_type", "resume");
      form.set("file", new Blob(["%PDF-1.7\nresume"], { type: "application/pdf" }), "cv.pdf");
      const request = new Request("http://web/api/tf/v1/candidate-cases/c1/attachments", {
        method: "POST", headers: { origin: "http://web" }, body: form,
      });
      expect(request.headers.has("content-length")).toBe(false);
      const result = await forward(request, ["v1", "candidate-cases", "c1", "attachments"]);
      expect(result.status).toBe(201);
      expect(receivedBytes).toBeGreaterThan(0);
      expect(receivedLength).toBe(String(receivedBytes));
      expect(receivedEncoding).toBeUndefined();
    } finally {
      await new Promise<void>((resolve, reject) => server.close((error) => error ? reject(error) : resolve()));
    }
  });

  it("returns an unauthorized problem without a session and never calls the API", async () => {
    const { forward, fetchImpl } = proxy(undefined);
    const response = await forward(new Request("http://web/api/tf/v1/candidate-cases"), ["v1", "candidate-cases"]);
    expect(response.status).toBe(401);
    expect(response.headers.get("content-type")).toBe("application/problem+json");
    expect(await response.json()).toMatchObject({ type: expect.stringMatching(/#unauthorized$/), instance: "/v1/candidate-cases" });
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("only proxies /v1 routes", async () => {
    const { forward } = proxy("t");
    expect((await forward(new Request("http://web/api/tf/metrics"), ["metrics"])).status).toBe(404);
    expect((await forward(new Request("http://web/api/tf/v1/../metrics"), ["v1", "..", "metrics"])).status).toBe(404);
  });

  it("rejects segments that decode to path separators", async () => {
    const { forward, fetchImpl } = proxy("t");
    for (const segment of ["../../metrics", "..\\metrics", "a/b", ""]) {
      const response = await forward(new Request("http://web/api/tf/v1/x"), ["v1", segment]);
      expect(response.status).toBe(404);
    }
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("rejects cross-origin state-changing requests", async () => {
    const { forward, fetchImpl } = proxy("t");
    const post = (headers: Record<string, string>) =>
      forward(new Request("http://web/api/tf/v1/requisitions", { method: "POST", headers, body: "{}" }), ["v1", "requisitions"]);
    expect((await post({ origin: "http://localhost:4000" })).status).toBe(403);
    expect((await post({ "sec-fetch-site": "same-site" })).status).toBe(403);
    expect((await post({})).status).toBe(403);
    expect(fetchImpl).not.toHaveBeenCalled();
    expect((await post({ "sec-fetch-site": "same-origin" })).status).toBe(200);
    expect((await forward(new Request("http://web/api/tf/v1/audit-events", { headers: { origin: "http://evil" } }), ["v1", "audit-events"])).status).toBe(200);
  });

  it("forwards the bearer token, query, body and allow-listed headers", async () => {
    const { forward, fetchImpl } = proxy("token-1");
    await forward(
      new Request("http://web/api/tf/v1/candidate-cases/c 1/stage?x=1", {
        method: "PATCH",
        headers: { "content-type": "application/json", "if-match": "3", cookie: "tf_session=secret", origin: "http://web" },
        body: JSON.stringify({ stage: "screening" }),
      }),
      ["v1", "candidate-cases", "c 1", "stage"],
    );
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [URL, RequestInit];
    expect(url.href).toBe("http://api:8000/v1/candidate-cases/c%201/stage?x=1");
    const headers = init.headers as Headers;
    expect(headers.get("authorization")).toBe("Bearer token-1");
    expect(headers.get("if-match")).toBe("3");
    expect(headers.get("cookie")).toBeNull();
    expect(new TextDecoder().decode(init.body as ArrayBuffer)).toBe('{"stage":"screening"}');
  });

  it("keeps Cache-Control so secret-bearing responses stay no-store", async () => {
    const { forward } = proxy(
      "t",
      vi.fn(async () => Response.json({ secret: { id: "s", value: "whsec_x" } }, { status: 201, headers: { "cache-control": "no-store", etag: '"1"' } })),
    );
    const response = await forward(
      new Request("http://web/api/tf/v1/webhook-endpoints", { method: "POST", headers: { origin: "http://web" }, body: "{}" }),
      ["v1", "webhook-endpoints"],
    );
    expect(response.headers.get("cache-control")).toBe("no-store");
    expect(response.headers.get("etag")).toBe('"1"');
  });

  it("passes API problems through unchanged", async () => {
    const body = { type: "x#forbidden", title: "Forbidden", status: 403, correlation_id: "c" };
    const { forward } = proxy(
      "t",
      vi.fn(async () =>
        new Response(JSON.stringify(body), {
          status: 403,
          headers: { "content-type": "application/problem+json", "x-correlation-id": "c", "set-cookie": "a=b" },
        }),
      ),
    );
    const response = await forward(new Request("http://web/api/tf/v1/audit-events"), ["v1", "audit-events"]);
    expect(response.status).toBe(403);
    expect(response.headers.get("x-correlation-id")).toBe("c");
    expect(response.headers.get("set-cookie")).toBeNull();
    expect(await response.json()).toEqual(body);
  });

  it("returns a service-unavailable problem when the token cannot be refreshed", async () => {
    const forward = createBffProxy({
      apiBaseUrl: "http://api:8000",
      appOrigin: "http://web",
      accessToken: async () => Promise.reject(new Error("keycloak down")),
    });
    const response = await forward(new Request("http://web/api/tf/v1/candidate-cases"), ["v1", "candidate-cases"]);
    expect(response.status).toBe(503);
  });

  it("returns a service-unavailable problem when the API is unreachable", async () => {
    const { forward } = proxy("t", vi.fn(async () => Promise.reject(new TypeError("fetch failed"))));
    const response = await forward(new Request("http://web/api/tf/v1/candidate-cases"), ["v1", "candidate-cases"]);
    expect(response.status).toBe(503);
    expect(await response.json()).toMatchObject({ type: expect.stringMatching(/#service-unavailable$/) });
  });
});
