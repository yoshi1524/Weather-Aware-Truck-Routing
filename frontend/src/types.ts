export type RiskLevel = "Low" | "Moderate" | "High" | "Severe" | "No Travel";

export type IntervalMiles = 10 | 25 | 50;

export type HeatmapMetric = "risk" | "wind" | "rain" | "snow";

export interface PlaceSuggestion {
  label: string;
  full_name: string;
  lat: number;
  lon: number;
}

export interface LocationPoint {
  label: string;
  lat: number;
  lon: number;
}

export interface CheckpointWeather {
  wind_mph: number;
  rain_in_hr: number;
  snow_in_hr: number;
  temp_f: number;
  weather_code: number;
}

export interface CheckpointRisk {
  level: RiskLevel;
  score: number;
  wind_risk: RiskLevel;
  rain_risk: RiskLevel;
  snow_risk: RiskLevel;
  drivers: string[];
  load_rule_applied: string | null;
}

export interface Checkpoint {
  index: number;
  mile_marker: number;
  segment_miles: number;
  lat: number;
  lon: number;
  elapsed_minutes: number;
  eta: string;
  weather: CheckpointWeather;
  risk: CheckpointRisk;
}

export interface RouteSummary {
  no_travel_miles: number;
  severe_miles: number;
  high_miles: number;
  moderate_miles: number;
  low_miles: number;
  avg_risk: number;
  worst_risk: RiskLevel;
  has_no_travel: boolean;
}

export interface RouteOption {
  route_index: number;
  label: string;
  via_summary: string;
  distance_miles: number;
  duration_minutes: number;
  eta: string;
  geometry: [number, number][];
  checkpoints: Checkpoint[];
  summary: RouteSummary;
  rank: number;
  recommended: boolean;
  recommendation_reason: string | null;
}

export interface HeatmapFrame {
  hour_offset: number;
  timestamp: string;
  wind: number[];
  rain: number[];
  snow: number[];
  risk: number[];
}

export interface CorridorHeatmapData {
  points: [number, number][];
  start_timestamp: string;
  frames: HeatmapFrame[];
}

export interface AnalyzeRoutesResponse {
  origin: LocationPoint;
  destination: LocationPoint;
  departure_time: string;
  load_weight_lb: number;
  interval_miles: IntervalMiles;
  recommended_route_index: number;
  routes: RouteOption[];
  heatmap: CorridorHeatmapData;
}
