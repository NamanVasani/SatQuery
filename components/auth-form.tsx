"use client";
// Sign in / sign up: a full-screen coastal photo; the frosted card rises from the bottom when you click
// anywhere (owner's login spec, 23 Dec). Escape or a click outside the card slides it back down.
import Link from "next/link";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Eye, EyeOff, Lock, Mail } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import TurnstileBox from "@/components/turnstile-box";
import SatQueryLogo from "@/components/satquery-logo";

export default function AuthForm({ mode }: { mode: "login" | "signup" }) {
  const { signIn } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [keep, setKeep] = useState(true);
  const [forgot, setForgot] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // Optional CAPTCHA (only when the server has it switched on).
  const [captcha, setCaptcha] = useState("");
  const [captchaNeeded, setCaptchaNeeded] = useState(false);
  const [captchaReset, setCaptchaReset] = useState(0);
  // Until the page's JavaScript runs, the form must not be sendable: a native submit would put the
  // email and password into the address bar (GET query string).
  const ready = useSyncExternalStore(
    () => () => {},
    () => true, // in the browser after hydration
    () => false, // server render and hydration
  );
  const login = mode === "login";
  // Sign-up, or a link that asks for the card (?open, ?error, ?next), opens it straight away.
  const linkOpens = useSyncExternalStore(
    () => () => {},
    () => ["open", "error", "next", "redirect"].some((key) => new URLSearchParams(window.location.search).has(key)),
    () => false,
  );
  const [chosen, setChosen] = useState<boolean | null>(null);
  const open = chosen ?? (!login || linkOpens);
  const touched = chosen !== null || open;
  const setOpen = (value: boolean | ((old: boolean) => boolean)) =>
    setChosen(typeof value === "function" ? value(open) : value);
  const emailRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (!open) return;
    const focus = window.setTimeout(() => emailRef.current?.focus(), 80);
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !busy) setChosen(false);
    };
    document.addEventListener("keydown", onKey);
    return () => {
      window.clearTimeout(focus);
      document.removeEventListener("keydown", onKey);
    };
  }, [open, busy]);
  // Closed: Enter or Space anywhere opens the card (keyboard users).
  useEffect(() => {
    if (open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      const target = event.target as HTMLElement;
      if (target.closest("a, button:not(.auth-scene-open), input, select, textarea")) return;
      event.preventDefault();
      setChosen(true);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);
  const emailBad = email.length > 0 && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email);
  const passwordShort = !login && password.length > 0 && password.length < 8;
  // Mouse users click anywhere; keyboard users press Enter/Space (handled above) or the focusable "Sign in" button.
  return (
    // oxlint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions
    <div
      className="auth-scene"
      data-open={open || undefined}
      onClick={() => {
        if (!busy) setOpen((value) => !value);
      }}
    >
      <button
        type="button"
        className="auth-scene-open"
        aria-hidden={open || undefined}
        tabIndex={open ? -1 : 0}
        onClick={(event) => {
          event.stopPropagation();
          setOpen(true);
        }}
      >
        {login ? "Sign in" : "Create account"}
      </button>
      <p className="auth-hint" data-gone={touched || undefined} aria-hidden="true">
        Click anywhere to {login ? "sign in" : "create your account"}
      </p>
      {/* oxlint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-noninteractive-element-interactions -- only stops the click reaching the background */}
      <section
        className="auth-card auth-glass"
        aria-labelledby="auth-title"
        aria-hidden={!open || undefined}
        inert={!open || undefined}
        onClick={(event) => event.stopPropagation()}
      >
        <div className="auth-logo">
          <SatQueryLogo size={34} />
          <span>
            <b>SatQuery</b> <i>AI</i>
          </span>
        </div>
        <h1 id="auth-title">{login ? "Welcome back" : "Create your account"}</h1>
        <p className="auth-sub">{login ? "Sign in to see your maps and reports." : "Sign up to see your maps and reports."}</p>
        <form
          method="post"
          noValidate
          onSubmit={async (event) => {
            event.preventDefault();
            if (!event.currentTarget.checkValidity()) {
              setError(login ? "Please enter your email and password." : "Please enter a valid email and a password of at least 8 characters.");
              return;
            }
            setBusy(true);
            setError("");
            try {
              await signIn(mode, email, password, captcha);
            } catch (cause) {
              setError(cause instanceof Error ? cause.message : "Please try again.");
              // A Turnstile token works once: get a fresh one for the next try.
              if (captchaNeeded) setCaptchaReset((count) => count + 1);
            } finally {
              setBusy(false);
            }
          }}
        >
          <label className="auth-field" htmlFor="auth-email">
            Email
          </label>
          <div className="auth-input" data-invalid={emailBad || undefined}>
            <Mail size={18} aria-hidden="true" />
            <input
              id="auth-email"
              ref={emailRef}
              type="email"
              name="email"
              autoComplete="email"
              placeholder="amara@example.com"
              required
              maxLength={320}
              value={email}
              aria-invalid={emailBad || undefined}
              onChange={(event) => setEmail(event.target.value)}
              disabled={busy}
            />
          </div>
          {emailBad && <p className="auth-field-error">Please enter a full email address.</p>}
          <label className="auth-field" htmlFor="auth-password">
            Password
          </label>
          <div className="auth-input" data-invalid={passwordShort || undefined}>
            <Lock size={18} aria-hidden="true" />
            <input
              id="auth-password"
              type={showPassword ? "text" : "password"}
              name="password"
              autoComplete={login ? "current-password" : "new-password"}
              required
              minLength={login ? 1 : 8}
              maxLength={256}
              value={password}
              aria-invalid={passwordShort || undefined}
              onChange={(event) => setPassword(event.target.value)}
              disabled={busy}
            />
            <button
              type="button"
              className="auth-eye"
              onClick={() => setShowPassword((value) => !value)}
              aria-label={showPassword ? "Hide password" : "Show password"}
              aria-pressed={showPassword}
            >
              {showPassword ? <EyeOff size={18} aria-hidden="true" /> : <Eye size={18} aria-hidden="true" />}
            </button>
          </div>
          {!login && <p className={passwordShort ? "auth-field-error" : "auth-field-help"}>Use at least 8 characters.</p>}
          {login && (
            <div className="auth-options">
              <label>
                <input type="checkbox" checked={keep} onChange={(event) => setKeep(event.target.checked)} />
                Keep me signed in
              </label>
              <button type="button" className="auth-link-button" onClick={() => setForgot((value) => !value)} aria-expanded={forgot}>
                Forgot password?
              </button>
            </div>
          )}
          {forgot && (
            <output className="auth-field-help">
              Password reset by email is not available yet. Please ask the SatQuery admin to reset it for you.
            </output>
          )}
          <TurnstileBox onToken={setCaptcha} onRequired={setCaptchaNeeded} resetKey={captchaReset} />
          <button className="auth-submit" type="submit" disabled={busy || !ready || (captchaNeeded && !captcha)}>
            {busy ? "Please wait…" : login ? "Sign in" : "Create account"}
          </button>
        </form>
        {error && (
          <p className="api-error" role="alert">
            {error}
          </p>
        )}
        <p className="auth-footer">
          {login ? "New here? " : "Already have an account? "}
          <Link href={login ? "/signup" : "/login?open"}>{login ? "Create a free account" : "Sign in"}</Link>
        </p>
      </section>
      {/* oxlint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-noninteractive-element-interactions -- only stops the click reaching the background */}
      <p className="auth-credit" onClick={(event) => event.stopPropagation()}>
        Photo: “Coastal aerial view of Caramujeira in the Algarve” by Rcuri17,{" "}
        <a href="https://commons.wikimedia.org/wiki/File:Coastal_aerial_view_of_Caramujeira_in_the_Algarve.jpg" target="_blank" rel="noreferrer">
          Wikimedia Commons
        </a>
        ,{" "}
        <a href="https://creativecommons.org/licenses/by-sa/4.0/" target="_blank" rel="noreferrer">
          CC BY-SA 4.0
        </a>{" "}
        (cropped, mirrored, resized).
      </p>
    </div>
  );
}
