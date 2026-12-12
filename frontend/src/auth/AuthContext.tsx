import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { api, refreshSession, setSession, whenSignedOut } from "../api/client";
import type { Session, User } from "../api/types";

interface Auth {
  user: User | null;
  /** True until the first check for an existing session has finished. */
  loading: boolean;
  signIn: (session: Session) => void;
  signOut: () => Promise<void>;
  forget: () => void;
}

const AuthContext = createContext<Auth | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  const forget = useCallback(() => {
    setSession(null);
    setUser(null);
  }, []);

  useEffect(() => {
    whenSignedOut(forget);
    refreshSession()
      .then((session) => setUser(session?.user ?? null))
      .catch(() => undefined)
      .finally(() => setLoading(false));
  }, [forget]);

  const signIn = useCallback((session: Session) => {
    setSession(session);
    setUser(session.user);
  }, []);

  const signOut = useCallback(async () => {
    await api("/auth/logout", { method: "POST" }).catch(() => undefined);
    forget();
  }, [forget]);

  const value = useMemo(
    () => ({ user, loading, signIn, signOut, forget }),
    [user, loading, signIn, signOut, forget],
  );
  return <AuthContext value={value}>{children}</AuthContext>;
}

export function useAuth(): Auth {
  const auth = useContext(AuthContext);
  if (!auth) throw new Error("useAuth needs an AuthProvider");
  return auth;
}
