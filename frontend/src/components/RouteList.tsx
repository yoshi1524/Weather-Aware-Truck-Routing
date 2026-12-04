import { AlertTriangle, CheckCircle2, Clock, Navigation, Route as RouteIcon, Square } from "lucide-react";
import type { RouteOption } from "../types";
import { RISK_BG_COLORS, RISK_TEXT_COLORS, formatDuration, formatEta } from "../utils/formatting";

interface RouteListProps {
  routes: RouteOption[];
  selectedRouteIndex: number;
  navigating: boolean;
  onSelectRoute: (idx: number) => void;
  onStartNavigation: (idx: number) => void;
  onStopNavigation: () => void;
}

export function RouteList({
  routes,
  selectedRouteIndex,
  navigating,
  onSelectRoute,
  onStartNavigation,
  onStopNavigation,
}: RouteListProps) {
  const ordered = [...routes].sort((a, b) => a.rank - b.rank);

  return (
    <div className="route-list">
      <div className="route-list-header">
        <h2>Route Options ({routes.length})</h2>
        <span className="rank-rule-hint">Ranked: Severe mi → High mi → Avg risk → Time</span>
      </div>

      {ordered.map((route) => {
        const isSelected = route.route_index === selectedRouteIndex;
        const isDrivingThis = isSelected && navigating;
        const { summary } = route;
        return (
          <div
            key={route.route_index}
            role="button"
            tabIndex={0}
            className={`route-card ${isSelected ? "selected" : ""} ${
              route.recommended ? "recommended" : ""
            }`}
            onClick={() => onSelectRoute(route.route_index)}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                onSelectRoute(route.route_index);
              }
            }}
          >
            <div className="route-card-top">
              <div>
                <div className="route-title-row">
                  <span className="route-name">{route.label}</span>
                  {route.recommended ? (
                    <span className="badge badge-rec">
                      <CheckCircle2 size={12} /> Recommended
                    </span>
                  ) : (
                    <span className="badge badge-rank">#{route.rank}</span>
                  )}
                </div>
                <div className="route-via">{route.via_summary}</div>
              </div>

              <span
                className="badge"
                style={{
                  backgroundColor: RISK_BG_COLORS[summary.worst_risk],
                  color: RISK_TEXT_COLORS[summary.worst_risk],
                }}
              >
                Max: {summary.worst_risk}
              </span>
            </div>

            {summary.has_no_travel && (
              <div className="no-travel-alert">
                <AlertTriangle size={13} />
                <span>
                  Contains {summary.no_travel_miles} mi of No Travel conditions
                </span>
              </div>
            )}

            {route.recommendation_reason && (
              <div className="rec-reason">{route.recommendation_reason}</div>
            )}

            <div className="route-metrics">
              <span>
                <RouteIcon size={13} /> {route.distance_miles.toFixed(1)} mi
              </span>
              <span>
                <Clock size={13} /> {formatDuration(route.duration_minutes)}
              </span>
              <span className="eta-text">ETA {formatEta(route.eta)}</span>
            </div>

            <div className="risk-breakdown">
              {summary.no_travel_miles > 0 && (
                <span className="risk-pill no-travel">
                  No Travel: {summary.no_travel_miles} mi
                </span>
              )}
              <span className={`risk-pill ${summary.severe_miles > 0 ? "severe" : "muted"}`}>
                Severe: {summary.severe_miles} mi
              </span>
              <span className={`risk-pill ${summary.high_miles > 0 ? "high" : "muted"}`}>
                High: {summary.high_miles} mi
              </span>
              <span className="risk-pill muted">
                Avg Risk: {summary.avg_risk.toFixed(2)}/5
              </span>
            </div>

            {isSelected && (
              <div className="route-card-actions">
                <button
                  type="button"
                  className={`start-nav-btn ${isDrivingThis ? "stop" : ""}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    if (isDrivingThis) {
                      onStopNavigation();
                    } else {
                      onStartNavigation(route.route_index);
                    }
                  }}
                >
                  {isDrivingThis ? (
                    <>
                      <Square size={13} /> Stop Navigation
                    </>
                  ) : (
                    <>
                      <Navigation size={13} /> Start
                    </>
                  )}
                </button>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
