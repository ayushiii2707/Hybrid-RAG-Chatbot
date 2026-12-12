import { lazy, Suspense } from "react";
import { useAuth } from "./auth/AuthContext";
import { Landing } from "./landing/Landing";

const ChatPage = lazy(() => import("./chat/ChatPage"));
const loading = <p className="loading">Loading…</p>;

export function App() {
  const { user, loading: checking } = useAuth();
  if (checking) return loading;
  if (!user) return <Landing />;
  return (
    <Suspense fallback={loading}>
      <ChatPage key={user.id} user={user} />
    </Suspense>
  );
}
