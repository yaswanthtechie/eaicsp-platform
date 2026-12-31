import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { AuthError, login, saveAuthSession } from "../api/auth";
import { Button } from "./ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card";
import { Input } from "./ui/input";
import { colors, radius, space } from "../tokens";
import { translateApiError } from "../utils/apiErrorTranslation";

interface LoginProps {
  onLogin: () => void;
  errorMessage?: string;
}

export default function Login({ onLogin, errorMessage }: LoginProps) {
  const { t } = useTranslation();

  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState(errorMessage ?? "");
  const [loading, setLoading] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    setError("");
    setLoading(true);

    try {
      const tokens = await login(username, password);
      saveAuthSession(tokens);
      onLogin();
    } catch (err) {
      if (err instanceof AuthError && err.status === 423) {
        setError(t("auth.accountLocked"));
      } else if (err instanceof AuthError && err.status === 429) {
        setError(t("auth.tooManyAttempts"));
      } else if (
        err instanceof AuthError &&
        err.status === 401 &&
        /password.{0,30}expir|expir.{0,30}password/i.test(err.message)
      ) {
        setError(t("auth.passwordExpired"));
      } else if (
        err instanceof AuthError &&
        err.code === "MFA_UNSUPPORTED"
      ) {
        setError(t("auth.mfaUnsupported"));
      } else if (
        err instanceof AuthError &&
        err.kind === "unsupported"
      ) {
        setError(t("auth.unsupportedAccount"));
      } else {
        setError(
          translateApiError(
            err,
            t,
            "auth.loginFailed",
            "auth.invalidCredentials",
          ),
        );
      }
    } finally {
      setLoading(false);
    }
  }

  return (
    <main
      style={{
        minHeight: "100vh",
        display: "grid",
        placeItems: "center",
        background: colors.bg,
        padding: space.lg,
      }}
    >
      <Card
        style={{
          width: "100%",
          maxWidth: 400,
          borderRadius: radius.lg,
        }}
      >
        <CardHeader>
          <CardTitle>{t("app.title")}</CardTitle>
        </CardHeader>

        <CardContent>
          <form
            onSubmit={handleSubmit}
            style={{
              display: "grid",
              gap: space.md,
            }}
          >
            <Input
              type="email"
              placeholder={t("auth.email")}
              aria-label={t("auth.email")}
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              autoComplete="username"
              required
            />

            <Input
              type="password"
              placeholder={t("auth.password")}
              aria-label={t("auth.password")}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              autoComplete="current-password"
              required
            />

            {error && (
              <p
                role="alert"
                style={{
                  margin: 0,
                  color: colors.danger,
                }}
              >
                {error}
              </p>
            )}

            <Button type="submit" disabled={loading}>
              {loading ? t("auth.signingIn") : t("auth.signIn")}
            </Button>
          </form>
        </CardContent>
      </Card>
    </main>
  );
}
