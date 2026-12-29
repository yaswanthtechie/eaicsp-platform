import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import Login from "../components/Login";
import { AuthError, login, saveAuthSession } from "../api/auth";
import en from "../i18n/locales/en.json";
import hi from "../i18n/locales/hi.json";

vi.mock("../api/auth", () => ({
  AuthError: class AuthError extends Error {
    kind: string;
    status?: number;
    code?: string;

    constructor(kind: string, message: string, status?: number, code?: string,) {
      super(message);
      this.name = "AuthError";
      this.kind = kind;
      this.status = status;
      this.code = code;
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
          "auth.accountLocked": "Your account is temporarily locked. Try again later.",
          "auth.tooManyAttempts": "Too many login attempts. Try again later.",
          "auth.passwordExpired": "Your password has expired. Reset your password.",
          "auth.loginFailed": "Login failed.",
          "auth.invalidCredentials": "Invalid email or password.",
          "auth.unsupportedAccount": "Your account is not configured to access this dashboard. Contact your administrator for assistance.",
          "auth.mfaUnsupported": "This dashboard does not support multi-factor sign-in yet.",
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

  it("has the correct temporary account lock message in both languages", () => {
    expect(en.auth.accountLocked).toBe(
      "Your account is temporarily locked. Try again later.",
    );

    expect(hi.auth.accountLocked).toBe(
      "आपका खाता अस्थायी रूप से लॉक है। कृपया कुछ देर बाद फिर प्रयास करें।",
    );
  });

  it("has the correct unsupported account message in both languages", () => {
    expect(en.auth.unsupportedAccount).toBe(
      "Your account is not configured to access this dashboard. Contact your administrator for assistance.",
    );

    expect(hi.auth.unsupportedAccount).toBe(
      "आपका खाता इस डैशबोर्ड का उपयोग करने के लिए कॉन्फ़िगर नहीं है। सहायता के लिए अपने व्यवस्थापक से संपर्क करें।",
    );
  });

  it("has the correct MFA unsupported message in both languages", () => {
    expect(en.auth.mfaUnsupported).toBe(
      "This dashboard does not support multi-factor sign-in yet.",
    );

    expect(hi.auth.mfaUnsupported).toBe(
      "यह डैशबोर्ड अभी मल्टी-फैक्टर साइन-इन का समर्थन नहीं करता है।",
    );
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

  it("shows the temporary account locked message for HTTP 423", async () => {
    vi.mocked(login).mockRejectedValueOnce(
      new AuthError("unauthorized", "Account locked", 423),
    );

    expect(await submitLogin()).toHaveTextContent(
      "Your account is temporarily locked. Try again later.",
    );

    expect(onLogin).not.toHaveBeenCalled();
  });

  it("shows a clear message when the account has no dashboard access", async () => {
    vi.mocked(login).mockRejectedValueOnce(
      new AuthError(
        "unsupported",
        "Your account's role does not have access to this dashboard.",
      ),
    );

    expect(await submitLogin()).toHaveTextContent(
      "Your account is not configured to access this dashboard. Contact your administrator for assistance.",
    );

    expect(onLogin).not.toHaveBeenCalled();
  });

  it("shows the MFA-specific message when MFA is unsupported", async () => {
    vi.mocked(login).mockRejectedValueOnce(
      new AuthError(
        "unsupported",
        "MFA is not supported",
        undefined,
        "MFA_UNSUPPORTED",
      ),
    );

    expect(await submitLogin()).toHaveTextContent(
      "This dashboard does not support multi-factor sign-in yet.",
    );

    expect(onLogin).not.toHaveBeenCalled();
  });

  it("shows the unsupported account message when the role is not assigned", async () => {
    vi.mocked(login).mockRejectedValueOnce(
      new AuthError(
        "unsupported",
        "User role is not assigned",
        401,
        "ROLE_UNASSIGNED",
      ),
    );

    expect(await submitLogin()).toHaveTextContent(
      "Your account is not configured to access this dashboard. Contact your administrator for assistance.",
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
