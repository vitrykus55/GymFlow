"use client";

import { useEffect, useId, useState, type InputHTMLAttributes, type ReactNode } from "react";

import { AlertIcon, EyeIcon, EyeOffIcon } from "@/components/icons";

export const inputClass =
  "mt-1.5 w-full min-w-0 rounded-xl border bg-white px-4 py-3 text-sm outline-none transition placeholder:text-muted/60 focus:border-ink focus:ring-4 focus:ring-lime/60 disabled:bg-canvas disabled:text-muted";

export const primaryButton =
  "inline-flex items-center justify-center gap-2 rounded-full bg-ink px-6 py-3 text-sm font-bold text-white transition hover:bg-black disabled:cursor-not-allowed disabled:opacity-50";

export const secondaryButton =
  "inline-flex items-center justify-center gap-2 rounded-full bg-canvas px-6 py-3 text-sm font-bold text-ink transition hover:bg-line disabled:cursor-not-allowed disabled:opacity-50";

type FieldProps = InputHTMLAttributes<HTMLInputElement> & {
  label: ReactNode;
  error?: string;
  hint?: ReactNode;
};

/** Labelled input with an optional hint and an inline validation error. */
export function Field({ label, error, hint, className = "", type, ...input }: FieldProps) {
  const id = useId();
  const [visible, setVisible] = useState(false);
  const isPassword = type === "password";
  const describedBy = error ? `${id}-error` : hint ? `${id}-hint` : undefined;

  return (
    <div className={`min-w-0 ${className}`}>
      <label htmlFor={id} className="block text-sm font-semibold">
        {label}
      </label>
      <div className="relative">
        <input
          id={id}
          type={isPassword && visible ? "text" : type}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy}
          className={`${inputClass} ${error ? "border-red-400" : "border-line"} ${isPassword ? "pr-12" : ""}`}
          {...input}
        />
        {isPassword && (
          <button
            type="button"
            onClick={() => setVisible((v) => !v)}
            aria-label={visible ? "Hide password" : "Show password"}
            className="absolute top-1/2 right-3 mt-0.5 -translate-y-1/2 rounded-lg p-1.5 text-muted hover:text-ink"
          >
            {visible ? <EyeOffIcon width={18} height={18} /> : <EyeIcon width={18} height={18} />}
          </button>
        )}
      </div>
      {error ? (
        <p id={`${id}-error`} className="mt-1.5 text-xs font-medium text-red-600">
          {error}
        </p>
      ) : hint ? (
        <p id={`${id}-hint`} className="mt-1.5 text-xs text-muted">
          {hint}
        </p>
      ) : null}
    </div>
  );
}

export function Avatar({
  firstName,
  lastName,
  size = "md",
}: {
  firstName: string;
  lastName: string;
  size?: "sm" | "md" | "lg";
}) {
  const initials = `${firstName[0] ?? ""}${lastName[0] ?? ""}`.toUpperCase();
  const sizes = { sm: "size-10 text-sm", md: "size-16 text-xl", lg: "size-24 text-3xl" };
  return (
    <span
      className={`grid shrink-0 place-items-center rounded-full bg-ink font-bold text-lime ${sizes[size]}`}
    >
      {initials}
    </span>
  );
}

export function Banner({ children, tone = "info" }: { children: ReactNode; tone?: "info" | "warn" }) {
  const tones = {
    info: "bg-lime/40 text-ink",
    warn: "bg-amber-50 text-amber-900 ring-1 ring-amber-200",
  };
  return (
    <div className={`flex items-start gap-3 rounded-2xl px-4 py-3 text-sm ${tones[tone]}`}>
      <AlertIcon width={18} height={18} className="mt-0.5 shrink-0" />
      <div>{children}</div>
    </div>
  );
}

export function Skeleton({ className = "" }: { className?: string }) {
  return <div className={`animate-pulse rounded-lg bg-line/70 ${className}`} />;
}

/** Centered dialog (bottom sheet on phones). Closes on Escape and on backdrop click. */
export function Modal({
  open,
  onClose,
  title,
  children,
  size = "md",
}: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  children: ReactNode;
  size?: "md" | "wide" | "lg";
}) {
  const id = useId();

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-end justify-center bg-black/40 p-4 backdrop-blur-sm sm:items-center"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={id}
        className={`max-h-[92vh] w-full overflow-y-auto rounded-3xl bg-surface p-6 shadow-2xl sm:p-8 ${
          size === "lg" ? "max-w-3xl" : size === "wide" ? "max-w-lg" : "max-w-md"
        }`}
        onClick={(e) => e.stopPropagation()}
      >
        <h2 id={id} className="text-2xl font-extrabold tracking-tight">
          {title}
        </h2>
        {children}
      </div>
    </div>
  );
}

/** A public code (usr_… / grp_… / prg_…) with a copy-to-clipboard button. */
export function CodeChip({ code, label }: { code: string; label?: string }) {
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      // Clipboard can be blocked; the code is still selectable.
    }
  }

  return (
    <div className="flex min-w-0 items-center gap-2 rounded-xl bg-canvas py-1.5 pr-1.5 pl-3">
      {label && <span className="shrink-0 text-xs font-semibold text-muted">{label}</span>}
      <code className="min-w-0 flex-1 truncate font-mono text-xs select-all">{code}</code>
      <button
        type="button"
        onClick={() => void copy()}
        className="shrink-0 rounded-lg bg-surface px-2.5 py-1 text-xs font-bold ring-1 ring-line hover:ring-ink"
      >
        {copied ? "Copied" : "Copy"}
      </button>
    </div>
  );
}

/** Segmented tabs. */
export function Tabs<T extends string>({
  value,
  onChange,
  options,
}: {
  value: T;
  onChange: (value: T) => void;
  options: { value: T; label: ReactNode }[];
}) {
  return (
    <div role="tablist" className="inline-flex flex-wrap gap-1 rounded-full bg-surface p-1 ring-1 ring-line">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="tab"
          aria-selected={value === o.value}
          onClick={() => onChange(o.value)}
          className={`rounded-full px-4 py-2 text-sm font-semibold transition ${
            value === o.value ? "bg-ink text-white" : "text-ink/70 hover:bg-canvas"
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Pill({
  children,
  tone = "neutral",
}: {
  children: ReactNode;
  tone?: "neutral" | "lime" | "dark" | "amber" | "red";
}) {
  const tones = {
    neutral: "bg-canvas text-ink/80",
    lime: "bg-lime text-ink",
    dark: "bg-ink text-white",
    amber: "bg-amber-100 text-amber-900",
    red: "bg-red-100 text-red-800",
  };
  return (
    <span className={`inline-flex shrink-0 items-center rounded-full px-2.5 py-0.5 text-xs font-bold ${tones[tone]}`}>
      {children}
    </span>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rounded-2xl border border-dashed border-line px-6 py-8 text-center">
      <p className="font-bold">{title}</p>
      {children && <div className="mt-1 text-sm text-muted">{children}</div>}
    </div>
  );
}

export function ErrorText({ children }: { children: ReactNode }) {
  if (!children) return null;
  return (
    <p className="rounded-xl bg-red-50 px-4 py-3 text-sm text-red-700" role="alert">
      {children}
    </p>
  );
}

export const dangerButton =
  "inline-flex items-center justify-center gap-2 rounded-full bg-red-600 px-6 py-3 text-sm font-bold text-white transition hover:bg-red-700 disabled:cursor-not-allowed disabled:opacity-50";

/** Yes/no dialog that runs an async action and shows its error. */
export function ConfirmDialog({
  title,
  children,
  confirmLabel,
  danger = false,
  onConfirm,
  onClose,
}: {
  title: ReactNode;
  children?: ReactNode;
  confirmLabel: string;
  danger?: boolean;
  onConfirm: () => Promise<void>;
  onClose: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function confirm() {
    setBusy(true);
    setError("");
    try {
      await onConfirm();
    } catch (err) {
      setError(err instanceof Error && err.message ? err.message : "Something went wrong.");
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} title={title}>
      {children && <div className="mt-2 text-sm text-muted">{children}</div>}
      {error && (
        <div className="mt-4">
          <ErrorText>{error}</ErrorText>
        </div>
      )}
      <div className="mt-6 flex justify-end gap-3">
        <button type="button" onClick={onClose} className={secondaryButton}>
          Cancel
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => void confirm()}
          className={danger ? dangerButton : primaryButton}
        >
          {busy ? "Working…" : confirmLabel}
        </button>
      </div>
    </Modal>
  );
}

const BUTTON_BASE =
  "inline-flex items-center justify-center gap-2 rounded-full font-bold transition disabled:cursor-not-allowed disabled:opacity-50";
const BUTTON_TONES = {
  primary: "bg-ink text-white hover:bg-black",
  secondary: "bg-canvas text-ink hover:bg-line",
  light: "bg-surface text-ink ring-1 ring-line hover:ring-ink",
  lime: "bg-lime text-ink hover:bg-lime-strong",
  glass: "bg-white/10 text-white hover:bg-white/20",
  "glass-danger": "bg-white/10 text-white hover:bg-red-500/80",
};
const BUTTON_SIZES = { md: "px-6 py-3 text-sm", sm: "px-4 py-2 text-sm" };

/** Button classes without conflicting utilities (so tone and size never fight). */
export function button(
  tone: keyof typeof BUTTON_TONES = "primary",
  size: keyof typeof BUTTON_SIZES = "md",
): string {
  return `${BUTTON_BASE} ${BUTTON_TONES[tone]} ${BUTTON_SIZES[size]}`;
}
