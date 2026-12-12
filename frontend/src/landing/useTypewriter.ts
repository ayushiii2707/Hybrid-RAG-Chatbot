import { useEffect, useState } from "react";

/** Reveals the text letter by letter, or at once for people who prefer less motion. */
export function useTypewriter(text: string, instant: boolean, speed = 30, delay = 300) {
  const [length, setLength] = useState(0);
  useEffect(() => {
    if (instant || length >= text.length) return;
    const timer = setTimeout(() => setLength(length + 1), length === 0 ? delay : speed);
    return () => clearTimeout(timer);
  }, [instant, length, text, speed, delay]);
  const shown = instant ? text.length : length;
  return { shown: text.slice(0, shown), done: shown >= text.length };
}
