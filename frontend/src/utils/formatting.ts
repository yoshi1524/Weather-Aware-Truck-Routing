import type { RiskLevel } from "../types";

export const RISK_COLORS: Record<RiskLevel, string> = {
  Low: "#16a34a",
  Moderate: "#eab308",
  High: "#f97316",
  Severe: "#dc2626",
  "No Travel": "#7e22ce",
};

export const RISK_BG_COLORS: Record<RiskLevel, string> = {
  Low: "#dcfce7",
  Moderate: "#fef9c3",
  High: "#ffedd5",
  Severe: "#fee2e2",
  "No Travel": "#f3e8ff",
};

export const RISK_TEXT_COLORS: Record<RiskLevel, string> = {
  Low: "#166534",
  Moderate: "#854d0e",
  High: "#9a3412",
  Severe: "#991b1b",
  "No Travel": "#581c87",
};

export function formatDuration(minutes: number): string {
  const total = Math.round(minutes);
  const h = Math.floor(total / 60);
  const m = total % 60;
  return h > 0 ? `${h}h ${m.toString().padStart(2, "0")}m` : `${m}m`;
}

export function formatEta(isoString: string): string {
  const date = new Date(isoString);
  return date.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

export function toLocalDateTimeInputValue(date: Date): string {
  const pad = (n: number) => n.toString().padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(
    date.getHours(),
  )}:${pad(date.getMinutes())}`;
}
