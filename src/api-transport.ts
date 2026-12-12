import ky, { HTTPError } from "ky";
import { z } from "zod";

/* The one path a request's failure takes to the screen: every call ends in an `ApiError` with the server's code and
   message, or a readable fallback when the answer is not the server's own. */
export class ApiError extends Error {
  constructor(readonly code: string, message: string, readonly status = 0) {
    super(message);
    this.name = "ApiError";
  }
}

export const errorSchema = z.object({ error: z.object({ code: z.string(), message: z.string() }) });
export const api = ky.create({ prefix: "/api/", credentials: "same-origin", retry: 0, timeout: 30000 });

const CONNECTION_MESSAGE = "서버에 연결하지 못했어요. 연결 상태를 확인하고 다시 시도해 주세요.";

/** A failed answer's decoded error body as an `ApiError`. A proxy or server error page may not be JSON; it still
 * becomes a readable message (`fallback`). */
function httpFailure(decoded: unknown, status: number, fallback: string): ApiError {
  const parsed = errorSchema.safeParse(decoded);
  return new ApiError(parsed.success ? parsed.data.error.code : "http_error",
    parsed.success ? parsed.data.error.message : fallback, status);
}

/** Runs a ky call and maps whatever it throws to an `ApiError`. Since ky 2 the error body is already read into
 * `error.data` (the response's own body is consumed), so the server's code comes from there. */
export async function request<T>(operation: () => Promise<T>): Promise<T> {
  try {
    return await operation();
  } catch (error) {
    if (error instanceof HTTPError) throw httpFailure(error.data, error.response.status, "요청을 처리하지 못했어요.");
    if (error instanceof z.ZodError) {
      throw new ApiError("invalid_response", "서버 응답 형식이 맞지 않아요. 입력 내용은 그대로 남아 있어요.");
    }
    if (error instanceof Error) throw new ApiError("connection", CONNECTION_MESSAGE);
    throw error;
  }
}

/** A JSON answer checked against its schema. */
export function response<T>(operation: () => Promise<Response>, schema: z.ZodType<T>): Promise<T> {
  return request(async () => {
    const result = await operation();
    const decoded: unknown = await result.json();
    return schema.parse(decoded);
  });
}

/** A plain `fetch` for answers that are files rather than JSON. An aborted request keeps its `AbortError` so the
 * caller can tell it from a failure; `fallback` is the message when the server's error is not its own JSON. */
export async function fetchFile(path: string, init: RequestInit, fallback: string): Promise<Response> {
  let result: Response;
  try {
    result = await fetch(path, { credentials: "same-origin", ...init });
  } catch (error) {
    if (error instanceof Error && error.name === "AbortError") throw error;
    throw new ApiError("connection", CONNECTION_MESSAGE);
  }
  if (!result.ok) throw httpFailure(await result.json().catch(() => null), result.status, fallback);
  return result;
}
