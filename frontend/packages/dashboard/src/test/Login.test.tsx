import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import Login from "../components/Login";
import { AuthError, login, saveAuthSession } from "../api/auth";

vi.mock("../api/auth", () => ({
  AuthError: class AuthError extends Error {
    kind: string;
    status?: number;

    constructor(kind: string, message: string, status?: number) {
      super(message);
      this.name = "AuthError";
      this.kind = kind;
      this.status = status;
    }
  },
  login: vi.fn(),
  saveAuthSession: vi.fn(),
}));

vi.mock("../utils/apiErrorTranslation", () => ({
  translateApiError: (
    _error: unknown,
    t: (key: string) => string,
    _fallback: string,
    key: string,
  ) => t(key),
}));

vi.mock("react-i18next", async (importOriginal) => {
  const actual =
    await importOriginal<typeof import("react-i18next")>();

  return {
    ...actual,
    useTranslation: () => ({
      t: (key: string) => {
        const translations: Record<string, string> = {
          "app.title": "Dashboard",
          "auth.email": "Email",
          "auth.password": "Password",
          "auth.signIn": "Sign in",
          "auth.signingIn": "Signing in...",
          "auth.accountLocked": "Your account is locked.",
          "auth.tooManyAttempts": "Too many login attempts. Try again later.",
          "auth.passwordExpired": "Your password has expired. Reset your password.",
          "auth.loginFailed": "Login failed.",
          "auth.invalidCredentials": "Invalid email or password.",
        };

        return translations[key] ?? key;
      },
    }),
  };
});

describe("Login error handling", () => {
  const onLogin = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
  });

  async function submitLogin() {
    render(<Login onLogin={onLogin} />);

    fireEvent.change(screen.getByLabelText("Email"), {
      target: { value: "user@example.com" },
    });

    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "password123" },
    });

    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    return screen.findByRole("alert");
  }

  it("shows the account locked message for HTTP 423", async () => {
    vi.mocked(login).mockRejectedValueOnce(
      new AuthError("unauthorized", "Account locked", 423),
    );

    expect(await submitLogin()).toHaveTextContent(
      "Your account is locked.",
    );

    expect(onLogin).not.toHaveBeenCalled();
  });

  it("shows the too many attempts message for HTTP 429", async () => {
    vi.mocked(login).mockRejectedValueOnce(
      new AuthError("unauthorized", "Too many attempts", 429),
    );

    expect(await submitLogin()).toHaveTextContent(
      "Too many login attempts. Try again later.",
    );

    expect(onLogin).not.toHaveBeenCalled();
  });

  it("shows the password expired message for HTTP 401", async () => {
    vi.mocked(login).mockRejectedValueOnce(
      new AuthError(
        "unauthorized",
        "Password has expired",
        401,
      ),
    );

    expect(await submitLogin()).toHaveTextContent(
      "Your password has expired. Reset your password.",
    );

    expect(onLogin).not.toHaveBeenCalled();
  });

  it("shows invalid credentials for a normal HTTP 401", async () => {
    vi.mocked(login).mockRejectedValueOnce(
      new AuthError(
        "unauthorized",
        "Incorrect username or password",
        401,
      ),
    );

    expect(await submitLogin()).toHaveTextContent(
      "Invalid email or password.",
    );

    expect(onLogin).not.toHaveBeenCalled();
  });

  it("saves the session and calls onLogin after successful login", async () => {
    const tokens = {
      access_token: "access-token",
      refresh_token: "refresh-token",
      token_type: "bearer",
    };

    vi.mocked(login).mockResolvedValueOnce(tokens);

    render(<Login onLogin={onLogin} />);

    fireEvent.change(screen.getByLabelText("Email"), {
      target: { value: "user@example.com" },
    });

    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "password123" },
    });

    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    await waitFor(() => {
      expect(saveAuthSession).toHaveBeenCalledWith(tokens);
      expect(onLogin).toHaveBeenCalledTimes(1);
    });
  });
});
