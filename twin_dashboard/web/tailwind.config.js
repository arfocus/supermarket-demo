/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: { 950: "#05080f", 900: "#0a0f1c", 850: "#0d1424", 800: "#111a2e", 700: "#1a2540", 600: "#25324f" },
        accent: { DEFAULT: "#38bdf8", soft: "#7dd3fc", deep: "#0284c7" },
        ok: "#34d399",
        warn: "#fbbf24",
        bad: "#f87171",
      },
      fontFamily: {
        sans: ["Inter Variable", "ui-sans-serif", "system-ui", "Segoe UI", "Roboto", "sans-serif"],
        mono: ["JetBrains Mono Variable", "ui-monospace", "SFMono-Regular", "Menlo", "monospace"],
      },
      boxShadow: {
        panel: "0 0 0 1px rgba(148,163,184,0.08), 0 10px 30px -12px rgba(0,0,0,0.6)",
        glow: "0 0 0 1px rgba(56,189,248,0.6), 0 0 24px -4px rgba(56,189,248,0.55)",
      },
    },
  },
  plugins: [],
};
