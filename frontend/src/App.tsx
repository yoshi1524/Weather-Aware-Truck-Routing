import { useState } from "react";
import { Truck } from "lucide-react";
import { analyzeRoutes } from "./api";
import { RouteForm } from "./components/RouteForm";
import { RouteList } from "./components/RouteList";
import { RouteMap } from "./components/RouteMap";
import type { AnalyzeRoutesResponse, IntervalMiles, LocationPoint } from "./types";
import { toLocalDateTimeInputValue } from "./utils/formatting";

function roundToNearest15Min(date: Date): Date {
  const ms = 1000 * 60 * 15;
  return new Date(Math.ceil(date.getTime() / ms) * ms);
}

export function App() {
  const [originText, setOriginText] = useState("Chicago, IL");
  const [destText, setDestText] = useState("Denver, CO");
  const [originLoc, setOriginLoc] = useState<LocationPoint | null>(null);
  const [destLoc, setDestLoc] = useState<LocationPoint | null>(null);
  const [departureLocal, setDepartureLocal] = useState(() =>
    toLocalDateTimeInputValue(roundToNearest15Min(new Date())),
  );
  const [loadWeightLb, setLoadWeightLb] = useState(42000);
  const [intervalMiles, setIntervalMiles] = useState<IntervalMiles>(25);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [data, setData] = useState<AnalyzeRoutesResponse | null>(null);
  const [selectedRouteIndex, setSelectedRouteIndex] = useState(0);
  const [navigating, setNavigating] = useState(false);

  async function runAnalysis(overrideInterval?: IntervalMiles) {
    if (!originText.trim() || !destText.trim()) {
      setError("Please enter both origin and destination.");
      return;
    }
    const step = overrideInterval ?? intervalMiles;
    setLoading(true);
    setError(null);

    try {
      const departureIso = new Date(departureLocal).toISOString();
      const result = await analyzeRoutes({
        origin: originLoc ?? originText.trim(),
        destination: destLoc ?? destText.trim(),
        departure_time: departureIso,
        load_weight_lb: loadWeightLb,
        interval_miles: step,
      });
      setData(result);
      setOriginLoc(result.origin);
      setDestLoc(result.destination);
      setOriginText(result.origin.label);
      setDestText(result.destination.label);
      setSelectedRouteIndex(result.recommended_route_index);
      setNavigating(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to analyze routes.");
    } finally {
      setLoading(false);
    }
  }

  function handleSwapLocations() {
    setOriginText(destText);
    setDestText(originText);
    setOriginLoc(destLoc);
    setDestLoc(originLoc);
  }

  function handleIntervalChange(next: IntervalMiles) {
    setIntervalMiles(next);
    if (data) {
      void runAnalysis(next);
    }
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <header className="brand-header">
          <div className="brand-icon">
            <Truck size={18} />
          </div>
          <div>
            <h1>Weather-Aware Truck Routing</h1>
            <p>Route safety, load-wind limits &amp; 48h corridor forecast</p>
          </div>
        </header>

        <RouteForm
          originText={originText}
          destText={destText}
          departureLocal={departureLocal}
          loadWeightLb={loadWeightLb}
          intervalMiles={intervalMiles}
          loading={loading}
          onOriginTextChange={(val) => {
            setOriginText(val);
            setOriginLoc(null);
          }}
          onDestTextChange={(val) => {
            setDestText(val);
            setDestLoc(null);
          }}
          onOriginPlaceSelect={setOriginLoc}
          onDestPlaceSelect={setDestLoc}
          onSwapLocations={handleSwapLocations}
          onDepartureChange={setDepartureLocal}
          onLoadWeightChange={setLoadWeightLb}
          onIntervalChange={handleIntervalChange}
          onSubmit={() => void runAnalysis()}
        />

        {error && (
          <div className="error-banner" role="alert">
            {error}
          </div>
        )}

        {data ? (
          <RouteList
            routes={data.routes}
            selectedRouteIndex={selectedRouteIndex}
            navigating={navigating}
            onSelectRoute={(idx) => {
              setSelectedRouteIndex(idx);
              if (navigating && idx !== selectedRouteIndex) {
                setNavigating(false);
              }
            }}
            onStartNavigation={(idx) => {
              setSelectedRouteIndex(idx);
              setNavigating(true);
            }}
            onStopNavigation={() => setNavigating(false)}
          />
        ) : (
          <div className="empty-state">
            Enter an origin, destination, departure time, and load weight to evaluate 3 route
            options against checkpoint ETAs and weather thresholds.
          </div>
        )}
      </aside>

      <main className="map-pane">
        <RouteMap
          data={data}
          selectedRouteIndex={selectedRouteIndex}
          navigating={navigating}
          onSelectRoute={setSelectedRouteIndex}
          onStartNavigation={() => setNavigating(true)}
          onStopNavigation={() => setNavigating(false)}
        />
      </main>
    </div>
  );
}

export default App;
