import { afterEach, describe, expect, it, vi } from "vitest";
import {
  getAuthSession,
  getUserIdentifierFromToken,
  refreshAuthSession,
  saveAuthSession,
} from "../api/auth";

function fakeJwt(): string {
  const payload = btoa(JSON.stringify({ role: "ceo", exp: 4102444800 }));
  return `header.${payload}.signature`;
}

function mockRefreshResponse() {
  return vi.fn(
    async () =>
      new Response(
        JSON.stringify({
          access_token: fakeJwt(),
          refresh_token: "new-refresh-token",
          token_type: "bearer",
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
  );
}

describe("getUserIdentifierFromToken", () => {
  it("returns user_id instead of the subject from the JWT", () => {
    const payload = btoa(
      JSON.stringify({
        role: "ceo",
        exp: 4102444800,
        sub: "user@example.com",
        user_id: "user-123",
      }),
    );
    const token = `header.${payload}.signature`;

    expect(getUserIdentifierFromToken(token)).toBe("user-123");
  });

  it("falls back to user_uuid when user_id is missing", () => {
    const payload = btoa(
      JSON.stringify({
        role: "ceo",
        exp: 4102444800,
        sub: "user@example.com",
        user_uuid: "uuid-123",
      }),
    );
    const token = `header.${payload}.signature`;

    expect(getUserIdentifierFromToken(token)).toBe("uuid-123");
  });

  it("returns null when user_id and user_uuid are missing", () => {
    const payload = btoa(
      JSON.stringify({
        role: "ceo",
        exp: 4102444800,
        sub: "user@example.com",
        username: "user",
        email: "user@example.com",
      }),
    );
    const token = `header.${payload}.signature`;

    expect(getUserIdentifierFromToken(token)).toBeNull();
  });
});

describe("refreshAuthSession", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    sessionStorage.clear();
  });

  it("shares one refresh request between concurrent callers", async () => {
    saveAuthSession({
      access_token: fakeJwt(),
      refresh_token: "old-refresh-token",
      token_type: "bearer",
    });
    const fetchMock = mockRefreshResponse();
    vi.stubGlobal("fetch", fetchMock);

    const [first, second] = await Promise.all([
      refreshAuthSession(),
      refreshAuthSession(),
    ]);

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(first).toBe(second);
    expect(getAuthSession()?.refresh_token).toBe("new-refresh-token");
  });

  it("starts a new request once the previous one has finished", async () => {
    saveAuthSession({
      access_token: fakeJwt(),
      refresh_token: "old-refresh-token",
      token_type: "bearer",
    });
    const fetchMock = mockRefreshResponse();
    vi.stubGlobal("fetch", fetchMock);

    await refreshAuthSession();
    await refreshAuthSession();

    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});
