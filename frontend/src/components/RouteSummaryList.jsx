import {
  ROUTE_SAFETY_BADGES,
  formatDuration,
  formatUtcTimestamp,
} from '../utils/riskColors'

export default function RouteSummaryList({
  analysis,
  originTimezone,
  selectedRouteId,
  onSelectRoute,
}) {
  if (!analysis) return null

  const {
    recommendation_status: recStatus,
    recommendation_reason: recReason,
    gross_weight_applied: grossApplied,
    routes = [],
  } = analysis
  const tz = originTimezone || analysis.origin_timezone || 'UTC'

  const bannerClass =
    recStatus === 'ALL_ROUTES_UNSAFE'
      ? 'banner-danger'
      : recStatus === 'PROVISIONAL_RECOMMENDATION'
        ? 'banner-warning'
        : 'banner-success'

  return (
    <section className="summary-section">
      <div className={`recommendation-banner ${bannerClass}`}>
        <strong>
          {recStatus === 'ALL_ROUTES_UNSAFE'
            ? 'NO TRAVEL ALERT — ALL ROUTES UNSAFE'
            : recStatus === 'PROVISIONAL_RECOMMENDATION'
              ? 'PROVISIONAL RECOMMENDATION (INCOMPLETE FORECAST)'
              : 'RECOMMENDED ROUTE'}
        </strong>
        <p>{recReason}</p>
      </div>

      <div className="info-note">
        <div>
          Times displayed in origin timezone: <strong>{tz}</strong> (Departure:{' '}
          {formatUtcTimestamp(analysis.departure_time_utc, tz)})
        </div>
        {!grossApplied && (
          <div>
            Gross vehicle weight was not supplied; TomTom bridge/road weight limits were not
            applied.
          </div>
        )}
      </div>

      <div className="route-cards">
        {routes.map((route) => {
          const badge = ROUTE_SAFETY_BADGES[route.safety_status] || ROUTE_SAFETY_BADGES.CAUTION
          const isSelected = route.route_id === selectedRouteId

          return (
            <button
              key={route.route_id}
              type="button"
              onClick={() => onSelectRoute(route.route_id)}
              className={`route-card ${isSelected ? 'route-card-selected' : ''}`}
            >
              <div className="route-card-header">
                <span className="route-title">{route.name}</span>
                <div className="badge-row">
                  {route.is_recommended && (
                    <span className="badge badge-rec">
                      {route.is_provisional ? 'Provisional Pick' : 'Recommended'}
                    </span>
                  )}
                  <span
                    className="badge"
                    style={{
                      backgroundColor: badge.bg,
                      color: badge.color,
                      borderColor: badge.border,
                    }}
                  >
                    {badge.label}
                  </span>
                </div>
              </div>

              <div className="route-metrics">
                <span>{route.total_miles.toFixed(1)} mi</span>
                <span>{formatDuration(route.travel_time_seconds)}</span>
                <span>ETA: {formatUtcTimestamp(route.arrival_time_utc, tz)}</span>
                <span>
                  Avg Risk:{' '}
                  {route.average_risk !== null ? route.average_risk.toFixed(2) : 'Unavailable'}
                </span>
              </div>

              <div className="mileage-breakdown">
                {route.no_travel_miles > 0 && (
                  <span className="chip chip-notravel">
                    No Travel: {route.no_travel_miles.toFixed(1)} mi
                  </span>
                )}
                <span className="chip chip-severe">Severe: {route.severe_miles.toFixed(1)} mi</span>
                <span className="chip chip-high">High: {route.high_miles.toFixed(1)} mi</span>
                <span className="chip chip-mod">Mod: {route.moderate_miles.toFixed(1)} mi</span>
                <span className="chip chip-low">Low: {route.low_miles.toFixed(1)} mi</span>
                {!route.forecast_coverage_complete && (
                  <span className="chip chip-uncovered">
                    Uncovered: {route.uncovered_miles.toFixed(1)} mi
                  </span>
                )}
              </div>

              {!route.forecast_coverage_complete && (
                <div className="coverage-warning">
                  Partial forecast coverage ({route.uncovered_miles.toFixed(1)} mi unverified)
                </div>
              )}
            </button>
          )
        })}
      </div>
    </section>
  )
}
