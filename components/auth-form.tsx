"use client";
import Link from "next/link";
import { useState, useSyncExternalStore } from "react";
import { useAuth } from "@/components/auth-provider";

export default function AuthForm({ mode }: { mode: "login" | "signup" }) {
  const { signIn } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // Until the page's JavaScript runs, the form must not be sendable: a native submit would put the
  // email and password into the address bar (GET query string).
  const ready = useSyncExternalStore(
    () => () => {},
    () => true, // in the browser after hydration
    () => false, // server render and hydration
  );
  const login = mode === "login";
  return (
    <section className="module-card auth-card">
      <p className="panel-eyebrow">{login ? "WELCOME BACK" : "CREATE YOUR ACCOUNT"}</p>
      <h1>{login ? "Sign in" : "Sign up"}</h1>
      <form
        method="post"
        onSubmit={async (event) => {
          event.preventDefault();
          setBusy(true);
          setError("");
          try {
            await signIn(mode, email, password);
          } catch (cause) {
            setError(cause instanceof Error ? cause.message : "Please try again.");
          } finally {
            setBusy(false);
          }
        }}
      >
        <label className="module-field">
          Email
          <input type="email" name="email" autoComplete="email" required maxLength={320} value={email} onChange={(event) => setEmail(event.target.value)} disabled={busy} />
        </label>
        <label className="module-field">
          Password
          <input
            type="password"
            name="password"
            autoComplete={login ? "current-password" : "new-password"}
            required
            minLength={login ? 1 : 8}
            maxLength={256}
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            disabled={busy}
          />
        </label>
        {!login && <p className="module-note">Use at least 8 characters.</p>}
        <button className="run-button" type="submit" disabled={busy || !ready}>
          {busy ? "Please wait…" : login ? "Sign in" : "Create account"}
        </button>
      </form>
      {error && (
        <p className="api-error" role="alert">
          {error}
        </p>
      )}
      <p className="module-note">
        {login ? "New to SatQuery? " : "Already have an account? "}
        <Link href={login ? "/signup" : "/login"}>{login ? "Create an account" : "Sign in"}</Link>
      </p>
    </section>
  );
}
