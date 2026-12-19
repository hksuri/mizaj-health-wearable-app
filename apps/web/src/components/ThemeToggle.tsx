"use client";

import { useTheme } from "@/lib/theme";

export function ThemeToggle() {
  const { theme, setTheme } = useTheme();
  const light = theme === "light";
  return (
    <div
      role="group"
      aria-label="Theme"
      className="flex gap-0.5 rounded-[11px] border border-[var(--m-hair)] bg-[var(--m-chip)] p-[3px]"
    >
      <button
        type="button"
        aria-label="Light mode"
        aria-pressed={light}
        onClick={() => setTheme("light")}
        className="flex h-[30px] w-[34px] items-center justify-center rounded-lg hover:bg-[var(--m-glass2)]"
        style={{
          background: light ? "var(--m-glass2)" : "transparent",
          color: light ? "var(--m-text)" : "var(--m-faint)",
        }}
      >
        <svg
          aria-hidden
          width="16"
          height="16"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.7"
          strokeLinecap="round"
        >
          <circle cx="12" cy="12" r="4" />
          <path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4" />
        </svg>
      </button>
      <button
        type="button"
        aria-label="Dark mode"
        aria-pressed={!light}
        onClick={() => setTheme("dark")}
        className="flex h-[30px] w-[34px] items-center justify-center rounded-lg hover:bg-[var(--m-glass2)]"
        style={{
          background: light ? "transparent" : "var(--m-glass2)",
          color: light ? "var(--m-faint)" : "var(--m-text)",
        }}
      >
        <svg
          aria-hidden
          width="16"
          height="16"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.7"
          strokeLinejoin="round"
        >
          <path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z" />
        </svg>
      </button>
    </div>
  );
}
