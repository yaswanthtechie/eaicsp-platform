import type { AccessTokenResponse, ErrorResponse } from "./generated/auth";
import {
  zAccessTokenResponse,
  zErrorResponse,
  zLogoutUserResponse,
} from "./generated/auth/zod.gen";
import * as z from "zod";
import type { UserRole } from "../mocks/user";

export type { UserRole };

export type AuthTokens = AccessTokenResponse;

export interface AuthSession extends AuthTokens {
  role: UserRole;
  userId?: string;
}

const zLoginResponse = z.object({
  access_token: z.string(),
  refresh_token: z.string(),
  token_type: z.string().optional(),
});

const zMfaChallenge = z.object({
  mfa_required: z.literal(true),
});

const zJwtPayload = z.object({
  exp: z.number().optional(),
  role: z.unknown().optional(),
  sub: z.unknown().optional(),
  user_id: z.unknown().optional(),
  user_uuid: z.unknown().optional(),
  userId: z.unknown().optional(),
  username: z.unknown().optional(),
  email: z.unknown().optional(),
});

const zStoredSession = z.object({
  access_token: z.string(),
  refresh_token: z.string(),
  token_type: z.string().optional(),
});

/**
 * "unauthorized" - the platform rejected us (wrong password, expired or
 *                  revoked token). The user has to sign in again.
 * "unavailable"  - the platform could not be reached or failed (5xx).
 *                  Worth retrying; not the user's fault.
 * "unsupported"  - signed in fine, but this dashboard can't serve the
 *                  account (role without a view, MFA account).
 */
export type AuthErrorKind = "unauthorized" | "unavailable" | "unsupported";

export type AuthErrorCode = "MFA_UNSUPPORTED" | "ROLE_UNASSIGNED";

export class AuthError extends Error {
  readonly kind: AuthErrorKind;
  readonly status?: number;
  readonly code?: AuthErrorCode;

  constructor(kind: AuthErrorKind, message: string, status?: number, code?: AuthErrorCode) {
    super(message);
    this.name = "AuthError";
    this.kind = kind;
    this.status = status;
    this.code = code;
  }
}

const SERVICE_UNAVAILABLE = "Authentication service is unavailable.";

// Empty means same origin: in dev, the Vite proxy forwards
// /api/v1/auth to the platform service on :8005 (see vite.config.ts).
const AUTH_BASE_URL: string = import.meta.env.VITE_AUTH_BASE_URL ?? "";

const AUTH_SESSION_KEY = "dashboard_auth";

async function postToAuth(path: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(`${AUTH_BASE_URL}/api/v1/auth${path}`, {
      method: "POST",
      ...init,
    });
  } catch {
    throw new AuthError("unavailable", SERVICE_UNAVAILABLE);
  }
}

async function errorFromResponse(response: Response): Promise<AuthError> {
  // When the platform is down, the Vite proxy answers with a 5xx
  // instead of the fetch failing, so treat 5xx as "unavailable" too.
  if (response.status >= 500) {
    return new AuthError("unavailable", SERVICE_UNAVAILABLE, response.status);
  }

  let message = `Authentication request failed (${response.status})`;

  try {
    const payload: unknown = await response.json();
    const parsed = zErrorResponse.safeParse(payload);

    if (parsed.success) {
      const body: ErrorResponse = parsed.data;
      message = body.detail;
    }
  } catch {
    // Keep the generic message for non-JSON error bodies.
  }

  if (
    response.status === 401 &&
    /user role is not assigned/i.test(message)
  ) {
    return new AuthError(
      "unsupported",
      message,
      response.status,
      "ROLE_UNASSIGNED",
    );
  }

  return new AuthError("unauthorized", message, response.status);
}

async function readTokens(
  response: Response,
  isLoginResponse = false,
): Promise<AuthTokens> {
  if (!response.ok) {
    throw await errorFromResponse(response);
  }

  let payload: unknown;

  try {
    payload = await response.json();
  } catch {
    console.warn("Authentication response failed validation.");
    throw new AuthError(
      "unavailable",
      "Unexpected response from the authentication service.",
    );
  }

  if (isLoginResponse) {
    if (zMfaChallenge.safeParse(payload).success) {
      throw new AuthError(
        "unsupported",
        "This account uses multi-factor sign-in, which the dashboard does not support yet.",
        undefined,
        "MFA_UNSUPPORTED",
      );
    }

    const parsed = zLoginResponse.safeParse(payload);

    if (!parsed.success) {
      console.warn("Authentication response failed validation.");
      throw new AuthError(
        "unavailable",
        "Unexpected response from the authentication service.",
      );
    }

    return {
      access_token: parsed.data.access_token,
      refresh_token: parsed.data.refresh_token,
      token_type: parsed.data.token_type ?? "bearer",
    };
  }

  const parsed = zAccessTokenResponse.safeParse(payload);

  if (!parsed.success) {
    console.warn("Authentication response failed validation.");
    throw new AuthError(
      "unavailable",
      "Unexpected response from the authentication service.",
    );
  }

  return parsed.data;
}

export async function login(
  username: string,
  password: string,
): Promise<AuthTokens> {
  const response = await postToAuth("/login", {
    headers: {
      "Content-Type": "application/x-www-form-urlencoded",
    },
    body: new URLSearchParams({
      username,
      password,
    }),
  });

  return readTokens(response, true);
}

export async function refreshAccessToken(
  refreshToken: string,
): Promise<AuthTokens> {
  const response = await postToAuth("/refresh", {
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      refresh_token: refreshToken,
    }),
  });

  return readTokens(response);
}

/**
 * Revoke the refresh token on the platform. The platform's /logout
 * requires the access token as a Bearer header, and rejects the call
 * with 401 without it.
 */
export async function logout(session: AuthTokens): Promise<void> {
  try {
    const response = await postToAuth("/logout", {
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${session.access_token}`,
      },
      body: JSON.stringify({
        refresh_token: session.refresh_token,
      }),
    });

    if (!response.ok) {
      return;
    }

    const payload: unknown = await response.json();
    const parsed = zLogoutUserResponse.safeParse(payload);

    if (!parsed.success) {
      console.warn("Logout response failed validation.");
    }
  } catch {
    // The local session is cleared by the caller either way.
  }
}

function decodeJwtPayload(token: string): z.infer<typeof zJwtPayload> {
  const parts = token.split(".");

  if (parts.length !== 3) {
    throw new AuthError("unauthorized", "Invalid authentication token.");
  }

  try {
    const base64 = parts[1].replace(/-/g, "+").replace(/_/g, "/");
    const paddedBase64 = base64.padEnd(Math.ceil(base64.length / 4) * 4, "=");
    const json = atob(paddedBase64);
    const payload: unknown = JSON.parse(json);

    const parsed = zJwtPayload.safeParse(payload);

    if (parsed.success) {
      return parsed.data;
    }
  } catch {
    // Fall through to the error below.
  }

  throw new AuthError("unauthorized", "Invalid authentication token.");
}

export function isUserRole(value: unknown): value is UserRole {
  return value === "ceo" || value === "warehouse_manager";
}

export function getRoleFromToken(accessToken: string): UserRole {
  const { role } = decodeJwtPayload(accessToken);

  if (!isUserRole(role)) {
    throw new AuthError(
      "unsupported",
      "Your account's role does not have access to this dashboard.",
    );
  }

  return role;
}

export function getUserIdentifierFromToken(accessToken: string): string | null {
  const { user_id, user_uuid } = decodeJwtPayload(accessToken);

  for (const identifier of [user_id, user_uuid]) {
    if (typeof identifier === "string" && identifier.trim().length > 0) {
      return identifier.trim();
    }
  }

  return null;
}

export function getTokenExpiry(accessToken: string): number {
  const { exp } = decodeJwtPayload(accessToken);

  if (typeof exp !== "number" || !Number.isFinite(exp)) {
    throw new AuthError(
      "unauthorized",
      "Authentication token does not contain an expiry.",
    );
  }

  return exp * 1000;
}

function toSession(tokens: AuthTokens): AuthSession {
  // Both throw for a token we can't use, so a bad token never
  // reaches the dashboard.
  getTokenExpiry(tokens.access_token);

  return {
    access_token: tokens.access_token,
    refresh_token: tokens.refresh_token,
    token_type: tokens.token_type,
    role: getRoleFromToken(tokens.access_token),
    userId: getUserIdentifierFromToken(tokens.access_token) ?? undefined,
  };
}

export function saveAuthSession(tokens: AuthTokens): AuthSession {
  const session = toSession(tokens);

  authSessionGeneration += 1;
  sessionStorage.setItem(AUTH_SESSION_KEY, JSON.stringify(session));

  return session;
}

export function getAuthSession(): AuthSession | null {
  const stored = sessionStorage.getItem(AUTH_SESSION_KEY);

  if (!stored) {
    return null;
  }

  try {
    const payload: unknown = JSON.parse(stored);
    const parsed = zStoredSession.safeParse(payload);

    if (!parsed.success) {
      throw new Error("Malformed session");
    }

    // The role is always re-read from the token, never trusted
    // from what was stored next to it.
    return toSession({
      access_token: parsed.data.access_token,
      refresh_token: parsed.data.refresh_token,
      token_type: parsed.data.token_type ?? "bearer",
    });
  } catch {
    sessionStorage.removeItem(AUTH_SESSION_KEY);
    return null;
  }
}

export function clearAuthSession(): void {
  authSessionGeneration += 1;
  sessionStorage.removeItem(AUTH_SESSION_KEY);
}

// The platform rotates refresh tokens: each /refresh revokes the old one.
// Two refreshes at the same time would send the same token, and the second
// would get 401. Share one in-flight request between all callers instead.
let refreshInFlight: Promise<AuthSession> | null = null;
let authSessionGeneration = 0;

async function doRefreshAuthSession(): Promise<AuthSession> {
  const session = getAuthSession();

  if (!session) {
    throw new AuthError("unauthorized", "No authentication session.");
  }

  const generation = authSessionGeneration;
  const tokens = await refreshAccessToken(session.refresh_token);

  if (generation !== authSessionGeneration) {
    throw new AuthError(
      "unauthorized",
      "Authentication session changed during refresh.",
    );
  }
  return saveAuthSession(tokens);
}

export function refreshAuthSession(): Promise<AuthSession> {
  if (refreshInFlight === null) {
    refreshInFlight = doRefreshAuthSession().finally(() => {
      refreshInFlight = null;
    });
  }

  return refreshInFlight;
}
