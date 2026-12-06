import { Moon, Sun } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { setTheme, useTheme } from "@/lib/theme";

export function ThemeToggle() {
  const dark = useTheme() === "dark";
  return (
    <Button
      variant="ghost"
      size="icon"
      onClick={() => setTheme(dark ? "light" : "dark")}
      aria-label={dark ? "Switch to light theme" : "Switch to dark theme"}
      title={dark ? "Light theme" : "Dark theme"}
    >
      {dark ? <Sun className="size-4" /> : <Moon className="size-4" />}
    </Button>
  );
}
