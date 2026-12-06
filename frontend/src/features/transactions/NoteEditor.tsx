import { useState } from "react";
import { toast } from "sonner";
import { useSetNotes } from "@/api/queries/transactions";
import { Button } from "@/components/ui/Button";

const MAX_LENGTH = 1000;

type Props = { id: number; notes: string | null; onDone: () => void };

/** Free text for one transaction; saving an empty note removes it. */
export function NoteEditor({ id, notes, onDone }: Props) {
  const save = useSetNotes();
  const [text, setText] = useState(notes ?? "");

  const submit = () =>
    save.mutate(
      { id, notes: text.trim() || null },
      {
        onSuccess: () => {
          toast.success(text.trim() ? "Note saved" : "Note removed");
          onDone();
        },
      },
    );

  return (
    <div className="flex flex-col gap-2">
      <textarea
        className="field min-h-16 w-full resize-y py-2"
        value={text}
        maxLength={MAX_LENGTH}
        // biome-ignore lint/a11y/noAutofocus: opened by a click on the note button
        autoFocus
        placeholder="Add a note, e.g. who it was for or why"
        aria-label="Note"
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") onDone();
          if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) submit();
        }}
      />
      <div className="flex items-center gap-2">
        <Button size="sm" variant="primary" loading={save.isPending} onClick={submit}>
          Save note
        </Button>
        <Button size="sm" variant="ghost" onClick={onDone}>
          Cancel
        </Button>
        <span className="ml-auto text-xs text-muted">Ctrl+Enter saves</span>
      </div>
    </div>
  );
}
