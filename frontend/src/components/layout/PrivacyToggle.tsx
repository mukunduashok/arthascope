import { Eye, EyeOff } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { REVEAL_MS, toggleAmountsHidden, useAmountsHidden } from "@/lib/privacy";

const MINUTES = REVEAL_MS / 60_000;

/** Shows or hides every amount in the app. Revealed amounts hide again by themselves. */
export function PrivacyToggle({ compact = false }: { compact?: boolean }) {
  const hidden = useAmountsHidden();
  return (
    <Button
      variant="secondary"
      size={compact ? "icon" : "sm"}
      className={compact ? undefined : "w-full"}
      onClick={toggleAmountsHidden}
      aria-pressed={!hidden}
      aria-label={hidden ? "Show amounts" : "Hide amounts"}
      title={hidden ? "Amounts are hidden. Click to show" : `Hides again after ${MINUTES} minutes`}
      icon={hidden ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
    >
      {!compact && (hidden ? "Show amounts" : "Hide amounts")}
    </Button>
  );
}
