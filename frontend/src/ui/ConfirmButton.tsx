import { useState } from "react";
import type { ReactNode } from "react";

interface Props {
  label: string;
  confirm: string;
  onConfirm: () => void;
  children: ReactNode;
  className?: string;
}

/** Asks once more in place before doing something that cannot be undone. */
export function ConfirmButton({
  label,
  confirm,
  onConfirm,
  children,
  className = "icon-button",
}: Props) {
  const [asking, setAsking] = useState(false);
  if (!asking) {
    return (
      <button
        type="button"
        className={className}
        aria-label={label}
        title={label}
        onClick={() => setAsking(true)}
      >
        {children}
      </button>
    );
  }
  return (
    <button
      type="button"
      className="button button-danger button-small"
      aria-label={`${confirm}: ${label}`}
      // The button replaces the one just pressed, so focus has to follow it.
      ref={(element) => element?.focus()}
      onBlur={() => setAsking(false)}
      onClick={() => {
        setAsking(false);
        onConfirm();
      }}
    >
      {confirm}
    </button>
  );
}
