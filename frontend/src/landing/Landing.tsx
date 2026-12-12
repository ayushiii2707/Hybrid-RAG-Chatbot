import { ArrowRight } from "lucide-react";
import { lazy, Suspense, useState } from "react";
import { AuthDialog } from "../auth/AuthDialog";
import { ThemeToggle, useTheme } from "../ui/theme";
import { useMediaQuery } from "../ui/useMediaQuery";
import { useTypewriter } from "./useTypewriter";
import WebGLErrorBoundary from "./WebGLErrorBoundary";

const ThreeScene = lazy(() => import("./ThreeScene"));
const HEADING = "Everything revolves around one thing — your convenience";

export function Landing() {
  const still = useMediaQuery("(prefers-reduced-motion: reduce)");
  const theme = useTheme();
  const { shown, done } = useTypewriter(HEADING, still);
  const [signingIn, setSigningIn] = useState(false);

  return (
    <main className="landing">
      <div className="landing-veil" aria-hidden />
      <div className="landing-scene" aria-hidden>
        <WebGLErrorBoundary>
          <Suspense>
            <ThreeScene theme={theme} still={still} />
          </Suspense>
        </WebGLErrorBoundary>
      </div>
      <p className="wordmark">Relatus</p>
      <div className="landing-content">
        <h1 aria-label={HEADING}>
          <span aria-hidden>{shown}</span>
        </h1>
        <div className="landing-side">
          <p>
            Thousands of data points. One centre of gravity. Chat about anything, add your own
            documents, and see exactly where each answer came from.
          </p>
          <button
            type="button"
            className="pill"
            data-ready={done}
            onClick={() => setSigningIn(true)}
          >
            Let&apos;s get started! <ArrowRight aria-hidden />
          </button>
        </div>
      </div>
      <ThemeToggle className="icon-button theme-fab" />
      {signingIn && <AuthDialog onClose={() => setSigningIn(false)} />}
    </main>
  );
}
