import { useMemo } from 'react'
import { formatUtcTimestamp } from '../utils/riskColors'

function summarizeFrame(frame) {
  const counts = {
    Low: 0,
    Moderate: 0,
    High: 0,
    Severe: 0,
    'No Travel': 0,
  }
  let maxWind = null
  let maxRain = null
  let maxSnow = null

  for (const pt of frame?.points || []) {
    if (pt.risk_status in counts) {
      counts[pt.risk_status] += 1
    }
    if (typeof pt.wind_mph === 'number' && Number.isFinite(pt.wind_mph)) {
      maxWind = maxWind === null ? pt.wind_mph : Math.max(maxWind, pt.wind_mph)
    }
    if (typeof pt.rain_in_hr === 'number' && Number.isFinite(pt.rain_in_hr)) {
      maxRain = maxRain === null ? pt.rain_in_hr : Math.max(maxRain, pt.rain_in_hr)
    }
    if (typeof pt.snow_in_hr === 'number' && Number.isFinite(pt.snow_in_hr)) {
      maxSnow = maxSnow === null ? pt.snow_in_hr : Math.max(maxSnow, pt.snow_in_hr)
    }
  }

  return {
    counts,
    maxWind,
    maxRain,
    maxSnow,
    unavailableCount: frame?.unavailable_count ?? 0,
  }
}

export default function ForecastSlider({
  heatmap,
  routeName,
  originTimezone,
  enabled,
  onToggle,
  hourOffset,
  onChangeOffset,
}) {
  const currentFrame = heatmap?.frames?.[hourOffset] || heatmap?.frames?.[0] || null
  const metrics = useMemo(() => summarizeFrame(currentFrame), [currentFrame])

  if (!heatmap || !heatmap.frames?.length || !currentFrame) return null

  const tz = originTimezone || 'UTC'

  return (
    <div className="heatmap-controls">
      <div className="heatmap-header">
        <label className="heatmap-toggle">
          <input
            type="checkbox"
            checked={enabled}
            onChange={(e) => onToggle(e.target.checked)}
          />
          <span>
            Weather Risk Heatmap{routeName ? ` — ${routeName}` : ''} (0–48h Forecast)
          </span>
        </label>

        <div className="heatmap-timestamps">
          <span>Reference (0h): {formatUtcTimestamp(heatmap.reference_time_utc, tz)}</span>
          <span>
            Showing (+{hourOffset}h): {formatUtcTimestamp(currentFrame.timestamp_utc, tz)}
          </span>
        </div>
      </div>

      <div className="slider-row">
        <span className="slider-bound">0h</span>
        <input
          type="range"
          min={0}
          max={heatmap.horizon_hours ?? 48}
          step={1}
          value={hourOffset}
          onChange={(e) => onChangeOffset(Number(e.target.value))}
          disabled={!enabled}
          aria-label="0 to 48 hour forecast slider"
        />
        <span className="slider-bound">48h</span>
      </div>

      {currentFrame.available ? (
        <div className="heatmap-metrics">
          <div className="mileage-breakdown">
            <span className="chip chip-low">Low: {metrics.counts.Low}</span>
            <span className="chip chip-mod">Moderate: {metrics.counts.Moderate}</span>
            <span className="chip chip-high">High: {metrics.counts.High}</span>
            <span className="chip chip-severe">Severe: {metrics.counts.Severe}</span>
            <span className="chip chip-notravel">No Travel: {metrics.counts['No Travel']}</span>
            {metrics.unavailableCount > 0 && (
              <span className="chip chip-uncovered">
                Unavailable: {metrics.unavailableCount}
              </span>
            )}
          </div>
          <div className="heatmap-peak-values">
            <span>
              Max Wind: {metrics.maxWind !== null ? `${metrics.maxWind.toFixed(1)} mph` : '—'}
            </span>
            <span>
              Max Rain: {metrics.maxRain !== null ? `${metrics.maxRain.toFixed(2)} in/hr` : '—'}
            </span>
            <span>
              Max Snow: {metrics.maxSnow !== null ? `${metrics.maxSnow.toFixed(2)} in/hr` : '—'}
            </span>
          </div>
        </div>
      ) : (
        <div className="heatmap-metrics">
          <div className="mileage-breakdown">
            <span className="chip chip-uncovered">
              Unavailable points: {metrics.unavailableCount}
            </span>
          </div>
        </div>
      )}

      {enabled && !currentFrame.available && (
        <div className="heatmap-unavailable">
          Forecast data is unavailable for +{hourOffset}h (
          {formatUtcTimestamp(currentFrame.timestamp_utc, tz)}). Heatmap overlay is hidden for
          this hour.
        </div>
      )}

      {enabled && currentFrame.available && currentFrame.partial && (
        <div className="heatmap-unavailable">
          Partial corridor coverage at +{hourOffset}h: {currentFrame.unavailable_count} sample
          point(s) unavailable (omitted, not treated as Low risk).
        </div>
      )}

      <div className="heatmap-legend">
        <span>Risk Legend:</span>
        <span className="legend-dot dot-low">Low</span>
        <span className="legend-dot dot-mod">Moderate</span>
        <span className="legend-dot dot-high">High</span>
        <span className="legend-dot dot-severe">Severe</span>
        <span className="legend-dot dot-notravel">No Travel</span>
      </div>
    </div>
  )
}
