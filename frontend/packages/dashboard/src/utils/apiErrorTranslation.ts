import type { TFunction } from "i18next";

interface ApiErrorDetails {
  name?: string;
  kind?: string;
  status?: number;
  message?: string;
  cause?: unknown;
}

export function getApiErrorTranslation(
  error: unknown,
  fallbackKey: string,
  unauthorizedKey = "common.apiErrors.unauthorized",
): { key: string; values?: { status: number } } {
  let current: unknown = error;

  while (current instanceof Error) {
    const details = current as Error & ApiErrorDetails;
    const message = details.message ?? "";

    if (details.kind === "unauthorized" || details.status === 401) {
      return { key: unauthorizedKey };
    }

    if (details.kind === "unsupported") {
      return { key: "common.apiErrors.unsupported" };
    }

    if (
      details.kind === "unavailable" ||
      (typeof details.status === "number" && details.status >= 500) ||
      /service.*unavailable|unavailable.*service/i.test(message)
    ) {
      return { key: "common.apiErrors.serviceUnavailable" };
    }

    if (/timed out|too long|timeout/i.test(message)) {
      return { key: "common.apiErrors.timeout" };
    }

    if (/invalid json|invalid format|contract|expected response/i.test(message)) {
      return { key: "common.apiErrors.invalidResponse" };
    }

    if (typeof details.status === "number") {
      return {
        key: "common.apiErrors.requestFailed",
        values: { status: details.status },
      };
    }

    current = details.cause;
  }

  return { key: fallbackKey };
}

export function translateApiError(
  error: unknown,
  t: TFunction,
  fallbackKey: string,
  unauthorizedKey = "common.apiErrors.unauthorized",
): string {
  const { key, values } = getApiErrorTranslation(
    error,
    fallbackKey,
    unauthorizedKey,
  );

  return values ? t(key, values) : t(key);
}
