import { Pencil } from "lucide-react";
import { type ReactNode, useState } from "react";
import { cn } from "@/lib/cn";

type Props = {
  /** The saved text, if any; `placeholder` stands in when there is none. */
  value: string | null;
  placeholder: string;
  maxLength: number;
  label: string;
  /** Called with the trimmed text, or null when it was cleared; not called when nothing changed. */
  onSave: (value: string | null) => void;
  disabled?: boolean;
  children?: ReactNode;
  className?: string;
};

/** Text you can rename in place: click to edit, Enter or leaving the field saves, Escape cancels. */
export function InlineText({
  value,
  placeholder,
  maxLength,
  label,
  onSave,
  disabled,
  children,
  className,
}: Props) {
  const [draft, setDraft] = useState<string | null>(null);

  const finish = (save: boolean) => {
    const next = (draft ?? "").trim() || null;
    setDraft(null);
    if (save && next !== value) onSave(next);
  };

  if (draft !== null) {
    return (
      <input
        className={cn("field h-7 w-full max-w-60 text-xs", className)}
        value={draft}
        maxLength={maxLength}
        // biome-ignore lint/a11y/noAutofocus: opened by a click on the text
        autoFocus
        aria-label={label}
        placeholder={placeholder}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={() => finish(true)}
        onKeyDown={(e) => {
          if (e.key === "Enter") finish(true);
          if (e.key === "Escape") finish(false);
        }}
      />
    );
  }
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={() => setDraft(value ?? "")}
      className={cn(
        "group inline-flex max-w-full cursor-pointer items-center gap-1.5 text-left disabled:cursor-wait",
        className,
      )}
      aria-label={label}
      title="Click to rename"
    >
      {children ?? (
        <span className={cn("truncate", !value && "text-muted italic")}>{value ?? placeholder}</span>
      )}
      <Pencil className="size-3 shrink-0 text-muted opacity-40 transition group-hover:opacity-100 group-focus-visible:opacity-100" />
    </button>
  );
}
