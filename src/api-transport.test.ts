import ky from "ky";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, request } from "./api-transport";

/* A failed ky answer reaches the caller as the server's own code and message. ky 2 reads the error body into
   `HTTPError.data` and leaves the response's body consumed, so reading it again would lose the code (the
   save-conflict dialog and the unsupported-file message both hang on it). The calls use an absolute URL: the test
   runtime's `Request` cannot resolve the dashboard's relative `/api/` prefix the way a page does. */
afterEach(() => vi.unstubAllGlobals());

const answer = (status: number, body: string, type = "application/json") =>
  vi.fn(async () => new Response(body, { status, headers: { "Content-Type": type } }));

describe("ky 응답의 실패", () => {
  it("409 JSON 에러는 서버의 코드와 메시지를 그대로 가진 ApiError가 된다", async () => {
    vi.stubGlobal("fetch", answer(409, JSON.stringify({ error: { code: "revision_conflict", message: "다른 곳에서 먼저 저장했어요." } })));
    const err = await request(() => ky.put("http://localhost/api/style", { json: {}, retry: 0 }).json()).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).code).toBe("revision_conflict");
    expect((err as ApiError).message).toBe("다른 곳에서 먼저 저장했어요.");
    expect((err as ApiError).status).toBe(409);
  });

  it("JSON이 아닌 에러 페이지는 상태를 지닌 읽을 수 있는 메시지가 된다", async () => {
    vi.stubGlobal("fetch", answer(502, "<html>Bad Gateway</html>", "text/html"));
    const err = await request(() => ky.get("http://localhost/api/session", { retry: 0 }).json()).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).code).toBe("http_error");
    expect((err as ApiError).message).toBe("요청을 처리하지 못했어요.");
    expect((err as ApiError).status).toBe(502);
  });
});
