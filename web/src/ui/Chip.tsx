import type { ReactNode } from "react";

type Tone = "neutral" | "accent" | "good" | "warn" | "bad" | "violet";

export function Chip({
  children,
  tone = "neutral",
  onClick,
  title,
  active,
}: {
  children: ReactNode;
  tone?: Tone;
  onClick?: () => void;
  title?: string;
  active?: boolean;
}) {
  const classes = ["chip", tone !== "neutral" ? `chip-${tone}` : "", active ? "chip-active" : ""]
    .filter(Boolean)
    .join(" ");
  if (onClick) {
    return (
      <button type="button" className={classes} onClick={onClick} title={title} aria-pressed={active}>
        {children}
      </button>
    );
  }
  return (
    <span className={classes} title={title}>
      {children}
    </span>
  );
}
