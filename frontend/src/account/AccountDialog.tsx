import { useState } from "react";
import type { FormEvent } from "react";
import { api } from "../api/client";
import type { Session, User } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Dialog } from "../ui/Dialog";
import { errorText } from "../ui/errorText";
import { Field } from "../ui/Field";

export function AccountDialog({ user, onClose }: { user: User; onClose: () => void }) {
  const { signIn, forget } = useAuth();
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  const submit = async (
    event: FormEvent<HTMLFormElement>,
    work: (values: Record<string, FormDataEntryValue>) => Promise<void>,
  ) => {
    event.preventDefault();
    const form = event.currentTarget;
    setError("");
    setNotice("");
    try {
      await work(Object.fromEntries(new FormData(form)));
      form.reset();
    } catch (problem) {
      setError(errorText(problem));
    }
  };

  return (
    <Dialog title="Account" onClose={onClose}>
      <p>
        Signed in as <strong>{user.email}</strong>
      </p>
      <p role="status" className="notice" hidden={!notice}>
        {notice}
      </p>
      <p role="alert" className="error" hidden={!error}>
        {error}
      </p>
      <form
        className="stack"
        onSubmit={(event) =>
          void submit(event, async (body) => {
            signIn(await api<Session>("/auth/change-password", { method: "POST", body }));
            setNotice("Your password was changed. Other devices were signed out.");
          })
        }
      >
        <h3>Change password</h3>
        <Field
          label="Current password"
          name="current_password"
          type="password"
          autoComplete="current-password"
          required
        />
        <Field
          label="New password"
          name="new_password"
          type="password"
          autoComplete="new-password"
          minLength={10}
          required
          hint="At least 10 characters."
        />
        <button type="submit" className="button button-primary">
          Change password
        </button>
      </form>
      <details className="danger-zone">
        <summary>Delete account</summary>
        <form
          className="stack"
          onSubmit={(event) =>
            void submit(event, async (body) => {
              await api("/auth/delete-account", { method: "POST", body });
              forget();
            })
          }
        >
          <p>
            This permanently deletes your account, conversations and documents. It cannot be undone.
          </p>
          <Field
            label="Confirm with your password"
            name="password"
            type="password"
            autoComplete="current-password"
            required
          />
          <button type="submit" className="button button-danger">
            Delete my account
          </button>
        </form>
      </details>
    </Dialog>
  );
}
