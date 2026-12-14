import { formatUtcTimestamp } from '../utils/riskColors'

function formatMileBound(value) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return String(Number(value.toFixed(1)))
}

function formatSegmentRange(cp) {
  if (
    typeof cp.segment_start_mile === 'number' &&
    typeof cp.segment_end_mile === 'number'
  ) {
    return `${formatMileBound(cp.segment_start_mile)}–${formatMileBound(cp.segment_end_mile)} mi`
  }
  return '—'
}

export default function CheckpointDrawer({
  route,
  originTimezone,
  selectedCheckpointIndex,
  onSelectCheckpoint,
}) {
  if (!route) return null
  const tz = originTimezone || 'UTC'

  return (
    <section className="checkpoint-panel">
      <div className="checkpoint-panel-header">
        <h3>
          Checkpoints — {route.name} ({route.checkpoints.length})
        </h3>
      </div>

      <div className="checkpoint-table-wrap">
        <table className="checkpoint-table">
          <thead>
            <tr>
              <th>Mile</th>
              <th>Span</th>
              <th>Segment Range</th>
              <th>ETA ({tz})</th>
              <th>Wind</th>
              <th>Rain</th>
              <th>Snow</th>
              <th>Risk</th>
              <th>Reason</th>
            </tr>
          </thead>
          <tbody>
            {route.checkpoints.map((cp) => (
              <tr
                key={cp.index}
                className={selectedCheckpointIndex === cp.index ? 'row-selected' : ''}
                onClick={() => onSelectCheckpoint(cp.index)}
              >
                <td>{cp.mile_marker.toFixed(1)}</td>
                <td>{cp.segment_miles.toFixed(1)} mi</td>
                <td style={{ whiteSpace: 'nowrap' }}>{formatSegmentRange(cp)}</td>
                <td>{formatUtcTimestamp(cp.eta_utc, tz)}</td>
                <td>{cp.weather_available ? `${cp.wind_mph.toFixed(1)} mph` : '—'}</td>
                <td>{cp.weather_available ? `${cp.rain_in_hr.toFixed(2)} in/h` : '—'}</td>
                <td>{cp.weather_available ? `${cp.snow_in_hr.toFixed(2)} in/h` : '—'}</td>
                <td>
                  <span className={`risk-pill risk-${cp.risk_status.toLowerCase().replace(' ', '-')}`}>
                    {cp.risk_status}
                  </span>
                </td>
                <td>{(cp.triggered_by || []).join('; ')}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}
