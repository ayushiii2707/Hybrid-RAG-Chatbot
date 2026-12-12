import { Check, KeyRound, LockKeyhole, Mail, UserRound } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { api, ApiError } from "../api/client";
import type { Session } from "../api/types";
import { Dialog } from "../ui/Dialog";
import { errorText } from "../ui/errorText";
import { Field } from "../ui/Field";
import { OrbitArt, OrbitMark } from "../ui/Orbit";
import { useAuth } from "./AuthContext";

type Step = "login" | "register" | "verify" | "forgot" | "reset";

const TITLES: Record<Step, string> = {
  login: "Sign in",
  register: "Create an account",
  verify: "Confirm your email",
  forgot: "Reset your password",
  reset: "Choose a new password",
};
const SUBTITLES: Record<Step, string> = {
  login: "Pick up where you left off.",
  register: "It takes less than a minute.",
  verify: "The code is in your inbox.",
  forgot: "We will email you a code.",
  reset: "Use the code we emailed you.",
};
const MIN_PASSWORD = 10;
const ACTIONS: Record<Step, string> = {
  login: "Sign in",
  register: "Create account",
  verify: "Confirm",
  forgot: "Send code",
  reset: "Change password",
};

export function AuthDialog({ onClose }: { onClose: () => void }) {
  const { signIn } = useAuth();
  const [step, setStep] = useState<Step>("login");
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  const form = useRef<HTMLFormElement>(null);
  // Each step replaces the form, so keyboard users start again at its first field.
  useEffect(() => form.current?.querySelector("input")?.focus(), [step]);

  const go = (next: Step, message = "") => {
    setStep(next);
    setError("");
    setNotice(message);
    setPassword("");
    setCode("");
  };

  const post = <T,>(path: string, body: unknown) =>
    api<T>(`/auth/${path}`, { method: "POST", body });

  const actions: Record<Step, () => Promise<void>> = {
    login: async () => signIn(await post<Session>("login", { email, password })),
    register: async () => {
      const result = await post<{ session: Session | null }>("register", {
        email,
        password,
        display_name: name,
      });
      if (result.session) signIn(result.session);
      else go("verify", `We sent a code to ${email}.`);
    },
    verify: async () => signIn(await post<Session>("verify-email", { email, code })),
    forgot: async () => {
      const { message } = await post<{ message: string }>("forgot-password", { email });
      go("reset", message);
    },
    reset: async () => {
      const { message } = await post<{ message: string }>("reset-password", {
        email,
        code,
        password,
      });
      go("login", message);
    },
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await actions[step]();
    } catch (problem) {
      if (problem instanceof ApiError && problem.code === "email_unverified") {
        go("verify", "Enter the code we emailed you.");
      } else {
        setError(errorText(problem));
      }
    } finally {
      setBusy(false);
    }
  };

  const resend = async () => {
    try {
      const { message } = await post<{ message: string }>("resend-code", { email });
      setNotice(message);
    } catch (problem) {
      setError(errorText(problem));
    }
  };

  const newPassword = step === "register" || step === "reset";
  return (
    <Dialog
      title={TITLES[step]}
      onClose={onClose}
      aside={
        <div className="auth-aside">
          <OrbitArt />
          <p className="auth-brand">
            <OrbitMark /> Relatus
          </p>
          <p className="auth-line">Ask anything. See where the answer came from.</p>
        </div>
      }
    >
      <p className="muted auth-subtitle">{SUBTITLES[step]}</p>
      <form ref={form} onSubmit={(event) => void submit(event)} className="stack" key={step}>
        <p role="status" className="notice" hidden={!notice}>
          {notice}
        </p>
        {step === "register" && (
          <Field
            label="Name"
            icon={<UserRound aria-hidden />}
            placeholder="What should we call you?"
            autoComplete="name"
            required
            maxLength={120}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        )}
        {step !== "verify" && (
          <Field
            label="Email"
            icon={<Mail aria-hidden />}
            placeholder="you@example.com"
            type="email"
            autoComplete="username"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        )}
        {(step === "verify" || step === "reset") && (
          <Field
            label="6-digit code"
            icon={<KeyRound aria-hidden />}
            inputMode="numeric"
            autoComplete="one-time-code"
            pattern="\d{6}"
            maxLength={6}
            required
            value={code}
            onChange={(e) => setCode(e.target.value)}
          />
        )}
        {(step === "login" || newPassword) && (
          <Field
            label={step === "reset" ? "New password" : "Password"}
            icon={<LockKeyhole aria-hidden />}
            type="password"
            autoComplete={newPassword ? "new-password" : "current-password"}
            required
            minLength={newPassword ? MIN_PASSWORD : undefined}
            hint={
              newPassword && (
                <span className="password-hint" data-met={password.length >= MIN_PASSWORD}>
                  <Check aria-hidden /> At least {MIN_PASSWORD} characters. A few random words work
                  well.
                </span>
              )
            }
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        )}
        <p role="alert" className="error" hidden={!error}>
          {error}
        </p>
        <button type="submit" className="button button-primary button-large" disabled={busy}>
          {busy ? "One moment…" : ACTIONS[step]}
        </button>
      </form>
      <nav className="auth-links" aria-label="Other options">
        {step === "login" && (
          <>
            <span>
              <span className="muted">New here?</span>{" "}
              <button type="button" className="link" onClick={() => go("register")}>
                Create an account
              </button>
            </span>
            <button type="button" className="link" onClick={() => go("forgot")}>
              Forgot password?
            </button>
          </>
        )}
        {step === "verify" && (
          <button type="button" className="link" onClick={() => void resend()}>
            Send a new code
          </button>
        )}
        {step !== "login" && (
          <button type="button" className="link" onClick={() => go("login")}>
            Back to sign in
          </button>
        )}
      </nav>
    </Dialog>
  );
}
