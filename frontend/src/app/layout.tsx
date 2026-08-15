import type { Metadata } from "next";
import { Instrument_Serif, Inter, JetBrains_Mono } from "next/font/google";
import "./globals.css";

import { AppProvider } from "@/context/AppContext";

// The three Chronicle families. Each exposes the CSS variable that
// globals.css's @theme inline block wires into the font-serif / font-sans /
// font-mono utilities. Fallback stacks mirror the previous :root declarations.
const serif = Instrument_Serif({
  subsets: ["latin"],
  weight: "400", // Instrument Serif's only upright weight
  variable: "--font-serif",
  display: "swap",
  fallback: ["Georgia", "serif"],
});

const sans = Inter({
  subsets: ["latin"],
  variable: "--font-sans",
  display: "swap",
  fallback: ["system-ui", "-apple-system", "Segoe UI", "sans-serif"],
});

const mono = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-mono",
  display: "swap",
  fallback: ["SFMono-Regular", "ui-monospace", "Menlo", "monospace"],
});

export const metadata: Metadata = {
  title: "Scheduler",
  description: "Multi-agent project scheduling.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${serif.variable} ${sans.variable} ${mono.variable}`}>
      <body>
        <AppProvider>{children}</AppProvider>
      </body>
    </html>
  );
}
