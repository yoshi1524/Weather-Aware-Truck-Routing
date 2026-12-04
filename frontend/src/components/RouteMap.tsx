import { useEffect, useMemo, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import { Box, Crosshair, Layers, LocateFixed, Navigation, Pause, Play, Square } from "lucide-react";
import type { AnalyzeRoutesResponse, Checkpoint, HeatmapMetric } from "../types";
import { RISK_BG_COLORS, RISK_COLORS, RISK_TEXT_COLORS, formatDuration, formatEta } from "../utils/formatting";

interface RouteMapProps {
  data: AnalyzeRoutesResponse | null;
  selectedRouteIndex: number;
  navigating: boolean;
  onSelectRoute: (idx: number) => void;
  onStartNavigation: () => void;
  onStopNavigation: () => void;
}

interface DriverPosition {
  lat: number;
  lon: number;
  accuracyMeters: number;
  heading: number | null;
}

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function buildCheckpointPopupHtml(routeLabel: string, cp: Checkpoint): string {
  const color = RISK_COLORS[cp.risk.level];
  const bg = RISK_BG_COLORS[cp.risk.level];
  const textColor = RISK_TEXT_COLORS[cp.risk.level];
  const loadNote = cp.risk.load_rule_applied
    ? `<div class="cp-load-rule">${escapeHtml(cp.risk.load_rule_applied)}</div>`
    : "";

  return `
    <div class="cp-popup">
      <div class="cp-popup-header">
        <strong>${escapeHtml(routeLabel)} · Mile ${cp.mile_marker.toFixed(1)}</strong>
        <span class="cp-risk-badge" style="background:${bg};color:${textColor};border:1px solid ${color}">
          ${escapeHtml(cp.risk.level)}
        </span>
      </div>
      <div class="cp-eta">ETA: ${escapeHtml(formatEta(cp.eta))}</div>
      <div class="cp-grid">
        <div><span>Wind</span><strong>${cp.weather.wind_mph.toFixed(1)} mph</strong></div>
        <div><span>Rain</span><strong>${cp.weather.rain_in_hr.toFixed(2)} in/hr</strong></div>
        <div><span>Snow</span><strong>${cp.weather.snow_in_hr.toFixed(2)} in/hr</strong></div>
        <div><span>Temp</span><strong>${cp.weather.temp_f.toFixed(0)} °F</strong></div>
      </div>
      ${loadNote}
    </div>
  `;
}

function normalizeHeatmapWeight(val: number, metric: HeatmapMetric): number {
  if (metric === "risk") return Math.min(1, Math.max(0.18, (val - 0.5) / 4.5));
  if (metric === "wind") return Math.min(1, Math.max(0.12, val / 60));
  if (metric === "rain") return val <= 0.01 ? 0 : Math.min(1, Math.max(0.18, val / 1.1));
  return val <= 0.02 ? 0 : Math.min(1, Math.max(0.2, val / 3.2));
}

function heatmapColorExpression(metric: HeatmapMetric): maplibregl.ExpressionSpecification {
  if (metric === "wind") {
    return [
      "interpolate",
      ["linear"],
      ["heatmap-density"],
      0, "rgba(56, 189, 248, 0)",
      0.2, "rgba(34, 197, 94, 0.45)",
      0.45, "rgba(234, 179, 8, 0.65)",
      0.7, "rgba(249, 115, 22, 0.78)",
      0.9, "rgba(220, 38, 38, 0.86)",
      1, "rgba(126, 34, 206, 0.92)",
    ];
  }
  if (metric === "rain") {
    return [
      "interpolate",
      ["linear"],
      ["heatmap-density"],
      0, "rgba(59, 130, 246, 0)",
      0.2, "rgba(59, 130, 246, 0.42)",
      0.45, "rgba(14, 165, 233, 0.64)",
      0.7, "rgba(234, 179, 8, 0.76)",
      0.9, "rgba(220, 38, 38, 0.86)",
      1, "rgba(126, 34, 206, 0.92)",
    ];
  }
  if (metric === "snow") {
    return [
      "interpolate",
      ["linear"],
      ["heatmap-density"],
      0, "rgba(148, 163, 184, 0)",
      0.2, "rgba(96, 165, 250, 0.45)",
      0.45, "rgba(129, 140, 248, 0.65)",
      0.75, "rgba(192, 132, 252, 0.8)",
      1, "rgba(126, 34, 206, 0.92)",
    ];
  }
  return [
    "interpolate",
    ["linear"],
    ["heatmap-density"],
    0, "rgba(22, 163, 74, 0)",
    0.18, "rgba(22, 163, 74, 0.42)",
    0.42, "rgba(234, 179, 8, 0.62)",
    0.64, "rgba(249, 115, 22, 0.74)",
    0.84, "rgba(220, 38, 38, 0.84)",
    1, "rgba(126, 34, 206, 0.9)",
  ];
}

function makeAccuracyPolygon(lat: number, lon: number, radiusMeters: number): GeoJSON.Feature {
  const steps = 40;
  const coords: [number, number][] = [];
  const dLat = radiusMeters / 111320;
  const dLon = radiusMeters / (111320 * Math.max(0.2, Math.cos((lat * Math.PI) / 180)));
  for (let i = 0; i <= steps; i++) {
    const theta = (i / steps) * Math.PI * 2;
    coords.push([lon + Math.cos(theta) * dLon, lat + Math.sin(theta) * dLat]);
  }
  return {
    type: "Feature",
    properties: {},
    geometry: { type: "Polygon", coordinates: [coords] },
  };
}

const EMPTY_FC: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: [] };

export function RouteMap({
  data,
  selectedRouteIndex,
  navigating,
  onSelectRoute,
  onStartNavigation,
  onStopNavigation,
}: RouteMapProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const styleReadyRef = useRef(false);
  const popupRef = useRef<maplibregl.Popup | null>(null);
  const hoverPopupRef = useRef<maplibregl.Popup | null>(null);
  const endpointMarkersRef = useRef<maplibregl.Marker[]>([]);
  const driverMarkerRef = useRef<maplibregl.Marker | null>(null);
  const watchIdRef = useRef<number | null>(null);
  const onSelectRouteRef = useRef(onSelectRoute);
  onSelectRouteRef.current = onSelectRoute;

  const [hourOffset, setHourOffset] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [heatmapVisible, setHeatmapVisible] = useState(true);
  const [metric, setMetric] = useState<HeatmapMetric>("risk");
  const [showLegend, setShowLegend] = useState(true);
  const [is3D, setIs3D] = useState(true);

  const [trackingDriver, setTrackingDriver] = useState(false);
  const [followDriver, setFollowDriver] = useState(false);
  const [driverPos, setDriverPos] = useState<DriverPosition | null>(null);
  const [geoError, setGeoError] = useState<string | null>(null);

  const activeFrame = useMemo(() => {
    if (!data?.heatmap.frames.length) return null;
    return data.heatmap.frames[Math.min(hourOffset, data.heatmap.frames.length - 1)];
  }, [data, hourOffset]);

  const selectedRoute = useMemo(() => {
    if (!data) return null;
    return data.routes.find((r) => r.route_index === selectedRouteIndex) ?? data.routes[0] ?? null;
  }, [data, selectedRouteIndex]);

  // Enter/exit live 3D navigation when Start / Stop is toggled
  useEffect(() => {
    if (navigating) {
      setTrackingDriver(true);
      setFollowDriver(true);
      setIs3D(true);
      const map = mapRef.current;
      if (map && data && !driverPos) {
        map.easeTo({
          center: [data.origin.lon, data.origin.lat],
          zoom: Math.max(map.getZoom(), 15),
          pitch: 60,
          duration: 700,
        });
      }
    } else {
      setFollowDriver(false);
    }
  }, [navigating]);

  // Initialize MapLibre GL JS with 3D buildings and overlay layers
  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;

    const cartoApiKey = import.meta.env.VITE_CARTO_API_KEY?.trim();
    const styleUrl = cartoApiKey
      ? `https://basemaps.cartocdn.com/gl/voyager-gl-style/style.json?key=${encodeURIComponent(cartoApiKey)}`
      : "https://tiles.openfreemap.org/styles/liberty";

    const map = new maplibregl.Map({
      container: containerRef.current,
      style: styleUrl,
      center: [-98.35, 39.5],
      zoom: 4,
      pitch: 45,
      bearing: 0,
      maxPitch: 70,
    });

    map.addControl(
      new maplibregl.NavigationControl({ showCompass: true, visualizePitch: true }),
      "top-left",
    );

    const hoverPopup = new maplibregl.Popup({
      closeButton: false,
      closeOnClick: false,
      offset: 10,
      className: "hover-tooltip-popup",
    });
    hoverPopupRef.current = hoverPopup;

    map.on("dragstart", () => {
      setFollowDriver(false);
    });

    map.on("load", () => {
      styleReadyRef.current = true;

      // Add 3D building extrusion layer for CARTO Protomaps style if not already provided
      const style = map.getStyle();
      const has3dBuildings = style.layers?.some((l) => l.type === "fill-extrusion");
      if (!has3dBuildings && style.sources?.protomaps) {
        const labelLayerId = style.layers?.find(
          (l) => l.type === "symbol" && (l.layout as Record<string, unknown> | undefined)?.["text-field"],
        )?.id;
        map.addLayer(
          {
            id: "buildings-3d",
            type: "fill-extrusion",
            source: "protomaps",
            "source-layer": "buildings",
            minzoom: 14,
            paint: {
              "fill-extrusion-color": "#cbd5e1",
              "fill-extrusion-height": ["coalesce", ["get", "height"], 10],
              "fill-extrusion-base": ["coalesce", ["get", "min_height"], 0],
              "fill-extrusion-opacity": 0.72,
            },
          },
          labelLayerId,
        );
      }

      map.addSource("corridor-heatmap-source", { type: "geojson", data: EMPTY_FC });
      map.addLayer({
        id: "corridor-heatmap-layer",
        type: "heatmap",
        source: "corridor-heatmap-source",
        paint: {
          "heatmap-weight": ["get", "weight"],
          "heatmap-intensity": ["interpolate", ["linear"], ["zoom"], 3, 0.7, 8, 1.05, 13, 1.3],
          "heatmap-radius": ["interpolate", ["linear"], ["zoom"], 3, 22, 6, 36, 9, 58, 12, 85],
          "heatmap-opacity": 0.78,
          "heatmap-color": heatmapColorExpression("risk"),
        },
      });

      map.addSource("driver-accuracy-source", { type: "geojson", data: EMPTY_FC });
      map.addLayer({
        id: "driver-accuracy-fill",
        type: "fill",
        source: "driver-accuracy-source",
        paint: {
          "fill-color": "#2563eb",
          "fill-opacity": 0.14,
        },
      });
      map.addLayer({
        id: "driver-accuracy-outline",
        type: "line",
        source: "driver-accuracy-source",
        paint: {
          "line-color": "#3b82f6",
          "line-width": 1.2,
          "line-opacity": 0.45,
        },
      });

      map.addSource("routes-source", { type: "geojson", data: EMPTY_FC });
      map.addLayer({
        id: "routes-inactive",
        type: "line",
        source: "routes-source",
        filter: ["==", ["get", "selected"], false],
        layout: { "line-join": "round", "line-cap": "round" },
        paint: {
          "line-color": "#64748b",
          "line-width": 3.5,
          "line-opacity": 0.6,
          "line-dasharray": [2, 2],
        },
      });
      map.addLayer({
        id: "routes-active-casing",
        type: "line",
        source: "routes-source",
        filter: ["==", ["get", "selected"], true],
        layout: { "line-join": "round", "line-cap": "round" },
        paint: {
          "line-color": "#ffffff",
          "line-width": 8.5,
          "line-opacity": 0.92,
        },
      });
      map.addLayer({
        id: "routes-active",
        type: "line",
        source: "routes-source",
        filter: ["==", ["get", "selected"], true],
        layout: { "line-join": "round", "line-cap": "round" },
        paint: {
          "line-color": "#0f172a",
          "line-width": 5,
          "line-opacity": 0.95,
        },
      });

      map.addSource("checkpoints-source", { type: "geojson", data: EMPTY_FC });
      map.addLayer({
        id: "checkpoints-inactive",
        type: "circle",
        source: "checkpoints-source",
        filter: ["==", ["get", "selected"], false],
        paint: {
          "circle-radius": 4,
          "circle-color": ["get", "color"],
          "circle-opacity": 0.58,
          "circle-stroke-width": 1,
          "circle-stroke-color": ["get", "color"],
        },
      });
      map.addLayer({
        id: "checkpoints-active",
        type: "circle",
        source: "checkpoints-source",
        filter: ["==", ["get", "selected"], true],
        paint: {
          "circle-radius": 6.5,
          "circle-color": ["get", "color"],
          "circle-opacity": 0.96,
          "circle-stroke-width": 2,
          "circle-stroke-color": "#ffffff",
        },
      });

      const handleRouteClick = (e: maplibregl.MapLayerMouseEvent) => {
        const idx = e.features?.[0]?.properties?.routeIndex;
        if (typeof idx === "number") onSelectRouteRef.current(idx);
      };
      map.on("click", "routes-inactive", handleRouteClick);
      map.on("click", "routes-active", handleRouteClick);

      for (const layerId of ["routes-inactive", "routes-active"]) {
        map.on("mouseenter", layerId, (e) => {
          map.getCanvas().style.cursor = "pointer";
          const props = e.features?.[0]?.properties;
          if (!props) return;
          hoverPopup
            .setLngLat(e.lngLat)
            .setHTML(
              `<strong>${escapeHtml(String(props.label))}</strong> (${escapeHtml(
                String(props.viaSummary),
              )}) · ${Number(props.distanceMiles).toFixed(0)} mi · Avg risk ${Number(
                props.avgRisk,
              ).toFixed(2)}`,
            )
            .addTo(map);
        });
        map.on("mousemove", layerId, (e) => {
          hoverPopup.setLngLat(e.lngLat);
        });
        map.on("mouseleave", layerId, () => {
          map.getCanvas().style.cursor = "";
          hoverPopup.remove();
        });
      }

      for (const cpLayer of ["checkpoints-inactive", "checkpoints-active"]) {
        map.on("click", cpLayer, (e) => {
          const feat = e.features?.[0];
          const props = feat?.properties;
          if (!feat || !props || feat.geometry.type !== "Point") return;
          const cpData = JSON.parse(String(props.cpJson)) as Checkpoint;
          popupRef.current?.remove();
          popupRef.current = new maplibregl.Popup({ maxWidth: "280px", offset: 12 })
            .setLngLat(feat.geometry.coordinates as [number, number])
            .setHTML(buildCheckpointPopupHtml(String(props.routeLabel), cpData))
            .addTo(map);
        });
        map.on("mouseenter", cpLayer, (e) => {
          map.getCanvas().style.cursor = "pointer";
          const props = e.features?.[0]?.properties;
          if (!props) return;
          hoverPopup
            .setLngLat(e.lngLat)
            .setHTML(
              `${escapeHtml(String(props.routeLabel))} · Mi ${Number(props.mileMarker).toFixed(
                0,
              )} · ${escapeHtml(String(props.riskLevel))} (${Number(props.windMph).toFixed(0)} mph)`,
            )
            .addTo(map);
        });
        map.on("mouseleave", cpLayer, () => {
          map.getCanvas().style.cursor = "";
          hoverPopup.remove();
        });
      }
    });

    mapRef.current = map;

    return () => {
      if (watchIdRef.current !== null) {
        navigator.geolocation.clearWatch(watchIdRef.current);
      }
      popupRef.current?.remove();
      hoverPopup.remove();
      for (const m of endpointMarkersRef.current) m.remove();
      driverMarkerRef.current?.remove();
      map.remove();
      mapRef.current = null;
      styleReadyRef.current = false;
    };
  }, []);

  // Reset forecast slider when new trip loads
  useEffect(() => {
    setHourOffset(0);
    setPlaying(false);
  }, [data?.departure_time, data?.origin.lat, data?.destination.lat]);

  // Fit bounds when new trip data loads (unless user is actively following GPS)
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !data || data.routes.length === 0 || followDriver) return;

    const bounds = new maplibregl.LngLatBounds();
    for (const r of data.routes) {
      for (const [lat, lon] of r.geometry) {
        bounds.extend([lon, lat]);
      }
    }
    if (!bounds.isEmpty()) {
      map.fitBounds(bounds, {
        padding: { top: 64, bottom: 110, left: 48, right: 48 },
        pitch: is3D ? 45 : 0,
        duration: 700,
      });
    }
  }, [data]);

  // Sync routes, checkpoints, and origin/destination pins
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    const syncOverlays = () => {
      if (!styleReadyRef.current) return;
      const routeSource = map.getSource("routes-source") as maplibregl.GeoJSONSource | undefined;
      const cpSource = map.getSource("checkpoints-source") as maplibregl.GeoJSONSource | undefined;
      if (!routeSource || !cpSource) return;

      for (const m of endpointMarkersRef.current) m.remove();
      endpointMarkersRef.current = [];
      popupRef.current?.remove();

      if (!data) {
        routeSource.setData(EMPTY_FC);
        cpSource.setData(EMPTY_FC);
        return;
      }

      const routeFeatures: GeoJSON.Feature[] = data.routes.map((route) => ({
        type: "Feature",
        properties: {
          routeIndex: route.route_index,
          selected: route.route_index === selectedRouteIndex,
          label: route.label,
          viaSummary: route.via_summary,
          distanceMiles: route.distance_miles,
          avgRisk: route.summary.avg_risk,
        },
        geometry: {
          type: "LineString",
          coordinates: route.geometry.map(([lat, lon]) => [lon, lat]),
        },
      }));
      routeSource.setData({ type: "FeatureCollection", features: routeFeatures });

      const cpFeatures: GeoJSON.Feature[] = [];
      for (const route of data.routes) {
        const isSelected = route.route_index === selectedRouteIndex;
        for (const cp of route.checkpoints) {
          cpFeatures.push({
            type: "Feature",
            properties: {
              selected: isSelected,
              routeLabel: route.label,
              mileMarker: cp.mile_marker,
              riskLevel: cp.risk.level,
              windMph: cp.weather.wind_mph,
              color: RISK_COLORS[cp.risk.level],
              cpJson: JSON.stringify(cp),
            },
            geometry: {
              type: "Point",
              coordinates: [cp.lon, cp.lat],
            },
          });
        }
      }
      cpSource.setData({ type: "FeatureCollection", features: cpFeatures });

      const makePin = (letter: string, cls: string, title: string, lat: number, lon: number) => {
        const el = document.createElement("div");
        el.className = `endpoint-pin ${cls}`;
        el.textContent = letter;
        el.title = title;
        return new maplibregl.Marker({ element: el }).setLngLat([lon, lat]).addTo(map);
      };

      endpointMarkersRef.current = [
        makePin("A", "origin", `Origin: ${data.origin.label}`, data.origin.lat, data.origin.lon),
        makePin("B", "dest", `Destination: ${data.destination.label}`, data.destination.lat, data.destination.lon),
      ];
    };

    if (styleReadyRef.current) {
      syncOverlays();
    } else {
      map.once("load", syncOverlays);
    }
  }, [data, selectedRouteIndex]);

  // Sync WebGL corridor heatmap when forecast slider or metric changes
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    const syncHeatmap = () => {
      if (!styleReadyRef.current) return;
      const source = map.getSource("corridor-heatmap-source") as maplibregl.GeoJSONSource | undefined;
      if (!source || !map.getLayer("corridor-heatmap-layer")) return;

      map.setLayoutProperty(
        "corridor-heatmap-layer",
        "visibility",
        heatmapVisible && data && activeFrame ? "visible" : "none",
      );
      map.setPaintProperty("corridor-heatmap-layer", "heatmap-color", heatmapColorExpression(metric));

      if (!data || !activeFrame || !heatmapVisible) {
        source.setData(EMPTY_FC);
        return;
      }

      const values = activeFrame[metric];
      const features: GeoJSON.Feature[] = [];
      for (let i = 0; i < data.heatmap.points.length; i++) {
        const [lat, lon] = data.heatmap.points[i];
        const weight = normalizeHeatmapWeight(values[i] ?? 0, metric);
        if (weight <= 0) continue;
        features.push({
          type: "Feature",
          properties: { weight },
          geometry: { type: "Point", coordinates: [lon, lat] },
        });
      }
      source.setData({ type: "FeatureCollection", features });
    };

    if (styleReadyRef.current) {
      syncHeatmap();
    } else {
      map.once("load", syncHeatmap);
    }
  }, [data, activeFrame, metric, heatmapVisible]);

  // Sync 3D pitch toggle
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    map.easeTo({
      pitch: is3D ? 55 : 0,
      bearing: is3D ? map.getBearing() : 0,
      duration: 500,
    });
  }, [is3D]);

  // Manage live driver geolocation watch
  useEffect(() => {
    if (!trackingDriver) {
      if (watchIdRef.current !== null) {
        navigator.geolocation.clearWatch(watchIdRef.current);
        watchIdRef.current = null;
      }
      return;
    }

    if (!("geolocation" in navigator)) {
      setGeoError("Geolocation is not supported by this browser.");
      setTrackingDriver(false);
      return;
    }

    setGeoError(null);
    watchIdRef.current = navigator.geolocation.watchPosition(
      (pos) => {
        setGeoError(null);
        setDriverPos({
          lat: pos.coords.latitude,
          lon: pos.coords.longitude,
          accuracyMeters: Math.min(2000, Math.max(10, pos.coords.accuracy || 25)),
          heading:
            typeof pos.coords.heading === "number" && !Number.isNaN(pos.coords.heading)
              ? pos.coords.heading
              : null,
        });
      },
      (err) => {
        setGeoError(err.message || "Unable to read driver GPS location.");
        setTrackingDriver(false);
        setFollowDriver(false);
        onStopNavigation();
      },
      { enableHighAccuracy: true, maximumAge: 3000, timeout: 12000 },
    );

    return () => {
      if (watchIdRef.current !== null) {
        navigator.geolocation.clearWatch(watchIdRef.current);
        watchIdRef.current = null;
      }
    };
  }, [trackingDriver]);

  // Render live driver puck + follow camera
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    const accuracySource = map.getSource("driver-accuracy-source") as
      | maplibregl.GeoJSONSource
      | undefined;

    if (!trackingDriver || !driverPos) {
      driverMarkerRef.current?.remove();
      driverMarkerRef.current = null;
      accuracySource?.setData(EMPTY_FC);
      return;
    }

    if (!driverMarkerRef.current) {
      const el = document.createElement("div");
      el.className = "driver-puck";
      el.innerHTML = `<span class="driver-puck-pulse"></span><span class="driver-puck-core"></span>`;
      driverMarkerRef.current = new maplibregl.Marker({ element: el })
        .setLngLat([driverPos.lon, driverPos.lat])
        .addTo(map);
    } else {
      driverMarkerRef.current.setLngLat([driverPos.lon, driverPos.lat]);
    }

    accuracySource?.setData({
      type: "FeatureCollection",
      features: [makeAccuracyPolygon(driverPos.lat, driverPos.lon, driverPos.accuracyMeters)],
    });

    if (followDriver) {
      map.easeTo({
        center: [driverPos.lon, driverPos.lat],
        zoom: Math.max(map.getZoom(), 14),
        pitch: is3D ? 60 : 0,
        bearing: is3D && driverPos.heading !== null ? driverPos.heading : map.getBearing(),
        duration: 600,
      });
    }
  }, [trackingDriver, driverPos, followDriver, is3D]);

  // Playback loop for 0-48h forecast slider
  useEffect(() => {
    if (!playing || !data) return;
    const id = window.setInterval(() => {
      setHourOffset((prev) => (prev >= 48 ? 0 : prev + 1));
    }, 350);
    return () => clearInterval(id);
  }, [playing, data]);

  function handleDriverButtonClick() {
    if (!trackingDriver) {
      setTrackingDriver(true);
      setFollowDriver(true);
      setIs3D(true);
    } else if (!followDriver) {
      setFollowDriver(true);
    } else {
      setTrackingDriver(false);
      setFollowDriver(false);
    }
  }

  return (
    <div className="map-stage">
      <div ref={containerRef} className="leaflet-container-el" />

      <div className="map-action-dock">
        <button
          type="button"
          className={`map-tool-btn ${is3D ? "active" : ""}`}
          onClick={() => setIs3D((v) => !v)}
          title="Toggle 3D perspective & buildings (Ctrl+drag or right-drag to tilt/rotate)"
        >
          <Box size={14} /> {is3D ? "3D" : "2D"}
        </button>

        {selectedRoute && !navigating && (
          <button
            type="button"
            className="map-tool-btn map-start-btn"
            onClick={onStartNavigation}
            title={`Start 3D navigation on ${selectedRoute.label}`}
          >
            <Navigation size={14} /> Start
          </button>
        )}

        <button
          type="button"
          className={`map-tool-btn ${trackingDriver ? "active" : ""}`}
          onClick={handleDriverButtonClick}
          title={
            !trackingDriver
              ? "Show & follow my live GPS location"
              : !followDriver
                ? "Recenter on driver location"
                : "Stop live location tracking"
          }
        >
          {trackingDriver && !followDriver ? <Crosshair size={14} /> : <LocateFixed size={14} />}
          {!trackingDriver ? "My Location" : !followDriver ? "Recenter" : "Following"}
        </button>
      </div>

      {navigating && selectedRoute && (
        <div className="nav-hud-bar">
          <div className="nav-hud-info">
            <span className="nav-hud-dot" />
            <div>
              <strong>
                {selectedRoute.label} · {selectedRoute.via_summary}
              </strong>
              <span className="nav-hud-meta">
                {selectedRoute.distance_miles.toFixed(1)} mi ·{" "}
                {formatDuration(selectedRoute.duration_minutes)} · ETA{" "}
                {formatEta(selectedRoute.eta)}
              </span>
            </div>
          </div>
          <div className="nav-hud-actions">
            {!followDriver && (
              <button
                type="button"
                className="nav-hud-recenter"
                onClick={() => setFollowDriver(true)}
              >
                <Crosshair size={13} /> Recenter
              </button>
            )}
            <button
              type="button"
              className="nav-hud-stop"
              onClick={() => {
                onStopNavigation();
                setTrackingDriver(false);
              }}
            >
              <Square size={12} /> Stop
            </button>
          </div>
        </div>
      )}

      {geoError && (
        <div className="geo-error-pill" role="status">
          {geoError}
        </div>
      )}

      <div className="map-legend-wrap">
        <button
          type="button"
          className="legend-toggle-btn"
          onClick={() => setShowLegend((s) => !s)}
        >
          <Layers size={14} /> Risk & Load Rules
        </button>

        {showLegend && (
          <div className="map-legend-card">
            <div className="legend-items">
              {(["Low", "Moderate", "High", "Severe", "No Travel"] as const).map((lvl) => (
                <div key={lvl} className="legend-item">
                  <span className="legend-dot" style={{ backgroundColor: RISK_COLORS[lvl] }} />
                  <span>{lvl}</span>
                </div>
              ))}
            </div>
            <div className="legend-rules">
              <div>Wind ≥55 mph → No Travel</div>
              <div>45–54 mph + &gt;30k lb → No Travel</div>
              <div>35–44 mph + &gt;40k lb → Severe</div>
            </div>
          </div>
        )}
      </div>

      {data && activeFrame && (
        <div className="forecast-dock">
          <div className="forecast-top">
            <div className="forecast-title">
              <button
                type="button"
                className="play-btn"
                onClick={() => setPlaying((p) => !p)}
                aria-label={playing ? "Pause forecast playback" : "Play 48-hour forecast"}
              >
                {playing ? <Pause size={14} /> : <Play size={14} />}
              </button>
              <div>
                <strong>Corridor Weather Heatmap</strong>
                <span className="forecast-time">
                  +{activeFrame.hour_offset}h · {formatEta(activeFrame.timestamp)}
                </span>
              </div>
            </div>

            <div className="forecast-controls">
              <div className="metric-pills">
                {(
                  [
                    ["risk", "Risk"],
                    ["wind", "Wind"],
                    ["rain", "Rain"],
                    ["snow", "Snow"],
                  ] as [HeatmapMetric, string][]
                ).map(([key, label]) => (
                  <button
                    key={key}
                    type="button"
                    className={metric === key && heatmapVisible ? "active" : ""}
                    onClick={() => {
                      setMetric(key);
                      setHeatmapVisible(true);
                    }}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <button
                type="button"
                className={`toggle-heatmap-btn ${heatmapVisible ? "on" : ""}`}
                onClick={() => setHeatmapVisible((v) => !v)}
              >
                {heatmapVisible ? "Hide Map" : "Show Map"}
              </button>
            </div>
          </div>

          <div className="slider-row">
            <span>0h</span>
            <input
              type="range"
              min={0}
              max={48}
              step={1}
              value={hourOffset}
              onChange={(e) => {
                setPlaying(false);
                setHourOffset(Number(e.target.value));
              }}
              aria-label="0 to 48 hour forecast slider"
            />
            <span>48h</span>
          </div>
        </div>
      )}
    </div>
  );
}
