import { afterEach, describe, expect, it, vi } from "vitest";
import { login } from "../api/auth";

function mockLoginResponse(status: number, body: unknown) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response(JSON.stringify(body), { status })),
  );
}

describe("login with real platform responses", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("reports MFA as unsupported when the platform sends a challenge without tokens", async () => {
    mockLoginResponse(200, {
      mfa_required: true,
      challenge_id: "challenge-1",
      message: "OTP sent. Verify the OTP to complete login.",
    });

    await expect(login("user@example.com", "synthetic")).rejects.toMatchObject({
      kind: "unsupported",
      code: "MFA_UNSUPPORTED",
    });
  });

  it("reports a missing role as an unsupported account", async () => {
    mockLoginResponse(401, { detail: "User role is not assigned" });

    await expect(login("user@example.com", "synthetic")).rejects.toMatchObject({
      kind: "unsupported",
      code: "ROLE_UNASSIGNED",
    });
  });
});
