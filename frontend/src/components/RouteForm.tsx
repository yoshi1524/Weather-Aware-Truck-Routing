import { useEffect, useRef, useState } from "react";
import { ArrowUpDown, Navigation } from "lucide-react";
import { geocodePlaces } from "../api";
import type { IntervalMiles, LocationPoint, PlaceSuggestion } from "../types";

interface LocationInputProps {
  id: string;
  label: string;
  placeholder: string;
  value: string;
  onChangeText: (text: string) => void;
  onSelectPlace: (place: LocationPoint) => void;
}

function LocationInput({
  id,
  label,
  placeholder,
  value,
  onChangeText,
  onSelectPlace,
}: LocationInputProps) {
  const [suggestions, setSuggestions] = useState<PlaceSuggestion[]>([]);
  const [open, setOpen] = useState(false);
  const [selectedLocked, setSelectedLocked] = useState(true);
  const wrapperRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      if (wrapperRef.current && !wrapperRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, []);

  useEffect(() => {
    if (selectedLocked || document.activeElement !== inputRef.current || value.trim().length < 2) {
      setSuggestions([]);
      return;
    }
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const rows = await geocodePlaces(value, controller.signal);
        setSuggestions(rows);
        setOpen(rows.length > 0 && document.activeElement === inputRef.current);
      } catch {
        // Ignore aborted or transient autocomplete errors
      }
    }, 260);
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [value, selectedLocked]);

  return (
    <div className="field" ref={wrapperRef}>
      <label htmlFor={id}>{label}</label>
      <div className="autocomplete-wrap">
        <input
          ref={inputRef}
          id={id}
          type="text"
          value={value}
          placeholder={placeholder}
          autoComplete="off"
          onChange={(e) => {
            setSelectedLocked(false);
            onChangeText(e.target.value);
          }}
          onFocus={() => {
            if (suggestions.length > 0 && !selectedLocked) setOpen(true);
          }}
          required
        />
        {open && suggestions.length > 0 && (
          <ul className="suggestions-list" role="listbox">
            {suggestions.map((item, idx) => (
              <li key={`${item.lat}-${item.lon}-${idx}`}>
                <button
                  type="button"
                  onClick={() => {
                    setSelectedLocked(true);
                    setOpen(false);
                    onChangeText(item.label);
                    onSelectPlace({ label: item.label, lat: item.lat, lon: item.lon });
                  }}
                >
                  <span className="suggestion-main">{item.label}</span>
                  {item.full_name !== item.label && (
                    <span className="suggestion-sub">{item.full_name}</span>
                  )}
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

interface RouteFormProps {
  originText: string;
  destText: string;
  departureLocal: string;
  loadWeightLb: number;
  intervalMiles: IntervalMiles;
  loading: boolean;
  onOriginTextChange: (val: string) => void;
  onDestTextChange: (val: string) => void;
  onOriginPlaceSelect: (loc: LocationPoint) => void;
  onDestPlaceSelect: (loc: LocationPoint) => void;
  onSwapLocations: () => void;
  onDepartureChange: (val: string) => void;
  onLoadWeightChange: (val: number) => void;
  onIntervalChange: (val: IntervalMiles) => void;
  onSubmit: () => void;
}

const WEIGHT_PRESETS = [
  { label: "15k lb", value: 15000 },
  { label: "35k lb", value: 35000 },
  { label: "45k lb", value: 45000 },
  { label: "80k lb", value: 80000 },
];

export function RouteForm({
  originText,
  destText,
  departureLocal,
  loadWeightLb,
  intervalMiles,
  loading,
  onOriginTextChange,
  onDestTextChange,
  onOriginPlaceSelect,
  onDestPlaceSelect,
  onSwapLocations,
  onDepartureChange,
  onLoadWeightChange,
  onIntervalChange,
  onSubmit,
}: RouteFormProps) {
  return (
    <form
      className="route-form"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit();
      }}
    >
      <div className="locations-group">
        <LocationInput
          id="origin-input"
          label="Origin"
          placeholder="City or address (e.g. Chicago, IL)"
          value={originText}
          onChangeText={onOriginTextChange}
          onSelectPlace={onOriginPlaceSelect}
        />

        <button
          type="button"
          className="swap-btn"
          onClick={onSwapLocations}
          title="Swap origin and destination"
          aria-label="Swap origin and destination"
        >
          <ArrowUpDown size={14} />
        </button>

        <LocationInput
          id="dest-input"
          label="Destination"
          placeholder="City or address (e.g. Denver, CO)"
          value={destText}
          onChangeText={onDestTextChange}
          onSelectPlace={onDestPlaceSelect}
        />
      </div>

      <div className="form-row-2">
        <div className="field">
          <label htmlFor="departure-input">Departure</label>
          <input
            id="departure-input"
            type="datetime-local"
            value={departureLocal}
            onChange={(e) => onDepartureChange(e.target.value)}
            required
          />
        </div>

        <div className="field">
          <label htmlFor="weight-input">Load Weight (lb)</label>
          <input
            id="weight-input"
            type="number"
            min={0}
            max={150000}
            step={500}
            value={loadWeightLb}
            onChange={(e) => onLoadWeightChange(Math.max(0, Number(e.target.value) || 0))}
            required
          />
        </div>
      </div>

      <div className="presets-row">
        {WEIGHT_PRESETS.map((preset) => (
          <button
            key={preset.value}
            type="button"
            className={`chip-btn ${loadWeightLb === preset.value ? "active" : ""}`}
            onClick={() => onLoadWeightChange(preset.value)}
          >
            {preset.label}
          </button>
        ))}
      </div>

      <div className="field">
        <label>Weather Sampling Interval</label>
        <div className="segmented-control">
          {([10, 25, 50] as IntervalMiles[]).map((step) => (
            <button
              key={step}
              type="button"
              className={intervalMiles === step ? "active" : ""}
              onClick={() => onIntervalChange(step)}
            >
              Every {step} mi
            </button>
          ))}
        </div>
      </div>

      <button
        type="submit"
        className="submit-btn"
        disabled={loading}
        aria-label={loading ? "Analyzing 3 routes and forecast" : undefined}
      >
        {loading ? (
          <span className="btn-spinner" aria-hidden="true" />
        ) : (
          <>
            <Navigation size={15} />
            Analyze Routes
          </>
        )}
      </button>
    </form>
  );
}
