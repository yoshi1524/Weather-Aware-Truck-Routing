import type { AnalyzeRoutesResponse, IntervalMiles, LocationPoint, PlaceSuggestion } from "./types";

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "";

export async function geocodePlaces(query: string, signal?: AbortSignal): Promise<PlaceSuggestion[]> {
  const trimmed = query.trim();
  if (trimmed.length < 2) return [];
  const res = await fetch(`${API_BASE}/api/geocode/?q=${encodeURIComponent(trimmed)}`, { signal });
  if (!res.ok) {
    throw new Error("Geocoding request failed");
  }
  const data = await res.json();
  return data.results ?? [];
}

export interface AnalyzePayload {
  origin: string | LocationPoint;
  destination: string | LocationPoint;
  departure_time: string;
  load_weight_lb: number;
  interval_miles: IntervalMiles;
}

export async function analyzeRoutes(payload: AnalyzePayload): Promise<AnalyzeRoutesResponse> {
  const res = await fetch(`${API_BASE}/api/routes/analyze/`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) {
    throw new Error(data.error || "Failed to analyze routes");
  }
  return data as AnalyzeRoutesResponse;
}
