import { useId, useState } from "react";
import type { InputHTMLAttributes, ReactNode } from "react";

interface Props extends InputHTMLAttributes<HTMLInputElement> {
  label: string;
  hint?: ReactNode;
  icon?: ReactNode;
}

export function Field({ label, hint, icon, type, ...input }: Props) {
  const id = useId();
  const [visible, setVisible] = useState(false);
  const masked = type === "password";
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <div className="field-box" data-icon={icon !== undefined} data-masked={masked}>
        {icon}
        <input
          id={id}
          type={masked && visible ? "text" : type}
          aria-describedby={hint ? `${id}-hint` : undefined}
          {...input}
        />
        {masked && (
          <button type="button" className="field-reveal" onClick={() => setVisible(!visible)}>
            {visible ? "Hide" : "Show"}
            <span className="sr-only"> what I typed</span>
          </button>
        )}
      </div>
      {hint && (
        <small id={`${id}-hint`} className="muted">
          {hint}
        </small>
      )}
    </div>
  );
}
