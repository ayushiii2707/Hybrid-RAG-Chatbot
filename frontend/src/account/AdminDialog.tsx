import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import type { User } from "../api/types";
import { Dialog } from "../ui/Dialog";
import { errorText } from "../ui/errorText";

interface Overview {
  users: number;
  documents_ready: number;
  documents_waiting: number;
  documents_failed: number;
  answers: number;
  from_documents: number;
  failed: number;
  liked: number;
  disliked: number;
  first_token_p50_ms: number | null;
}

type ManagedUser = User & { is_active: boolean };

export default function AdminDialog({ user, onClose }: { user: User; onClose: () => void }) {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [users, setUsers] = useState<ManagedUser[]>([]);
  const [error, setError] = useState("");

  const load = useCallback(
    () =>
      Promise.all([api<Overview>("/admin/overview"), api<ManagedUser[]>("/admin/users?limit=200")])
        .then(([numbers, people]) => {
          setOverview(numbers);
          setUsers(people);
        })
        .catch((problem: unknown) => setError(errorText(problem))),
    [],
  );
  useEffect(() => void load(), [load]);

  const update = (id: string, body: Partial<Pick<ManagedUser, "role" | "is_active">>) => {
    setError("");
    api(`/admin/users/${id}`, { method: "PATCH", body })
      .catch((problem: unknown) => setError(errorText(problem)))
      .finally(() => void load());
  };

  const wait = overview?.first_token_p50_ms;
  const numbers: [string, string | number][] = overview
    ? [
        ["Answers", overview.answers],
        ["Used documents", overview.from_documents],
        ["Failed", overview.failed],
        ["Liked / disliked", `${overview.liked} / ${overview.disliked}`],
        ["Typical wait for first word", wait == null ? "–" : `${(wait / 1000).toFixed(1)} s`],
        ["Documents ready", overview.documents_ready],
        ["Documents waiting", overview.documents_waiting],
        ["Documents failed", overview.documents_failed],
      ]
    : [];

  return (
    <Dialog title="Administration" onClose={onClose} wide>
      <p role="alert" className="error" hidden={!error}>
        {error}
      </p>
      <h3>Last 7 days</h3>
      <dl className="stats">
        {numbers.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      <h3>Users</h3>
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
      <div className="table-scroll" tabIndex={0} role="region" aria-label="Users">
        <table>
          <thead>
            <tr>
              <th scope="col">Email</th>
              <th scope="col">Role</th>
              <th scope="col">Active</th>
            </tr>
          </thead>
          <tbody>
            {users.map((person) => (
              <tr key={person.id}>
                <td>{person.email}</td>
                <td>
                  <select
                    aria-label={`Role of ${person.email}`}
                    value={person.role}
                    disabled={person.id === user.id}
                    onChange={(event) =>
                      update(person.id, { role: event.target.value as User["role"] })
                    }
                  >
                    <option value="user">User</option>
                    <option value="admin">Administrator</option>
                  </select>
                </td>
                <td>
                  <input
                    type="checkbox"
                    aria-label={`${person.email} is active`}
                    checked={person.is_active}
                    disabled={person.id === user.id}
                    onChange={(event) => update(person.id, { is_active: event.target.checked })}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Dialog>
  );
}
