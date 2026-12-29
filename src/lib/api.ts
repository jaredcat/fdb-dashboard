import { locale, t } from "./i18n";

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}

export async function api<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(path, {
    method: body === undefined ? "GET" : "POST",
    cache: "no-store",
    headers: {
      "Accept-Language": locale(),
      ...(body !== undefined && {
        "Content-Type": "application/json",
        "X-FDB-CSRF": "1",
      }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  let data: unknown;
  try {
    data = await response.json();
  } catch {
    throw new ApiError(t("error.unexpected"), response.status);
  }
  if (!response.ok) {
    const message =
      typeof data === "object" &&
      data !== null &&
      "error" in data &&
      typeof data.error === "string" &&
      data.error
        ? data.error
        : t("error.request_failed");
    throw new ApiError(message, response.status);
  }
  return data as T;
}
