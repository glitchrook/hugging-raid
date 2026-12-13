import { setTheme, useTheme } from "../theme";
import { t } from "../i18n";
import { MoonIcon, SunIcon } from "./ui/icons";
import { IconButton } from "./ui/IconButton";

/**
 * The one theme switch. It is a toggle button for the dark theme: pressed
 * means dark is in force, and the name says which theme pressing turns on.
 */
export function ThemeToggle() {
  const theme = useTheme();
  const dark = theme === "dark";
  const label = dark ? t.shell.switchToLightTheme : t.shell.switchToDarkTheme;
  return (
    <IconButton
      icon={dark ? <MoonIcon /> : <SunIcon />}
      label={label}
      className="theme-toggle"
      aria-pressed={dark}
      onClick={() => setTheme(dark ? "light" : "dark")}
    />
  );
}
