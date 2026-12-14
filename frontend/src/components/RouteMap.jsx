import { useEffect } from 'react'
import {
  CircleMarker,
  MapContainer,
  Polyline,
  Popup,
  TileLayer,
  useMap,
} from 'react-leaflet'
import L from 'leaflet'
import {
  CHECKPOINT_COLORS,
  ROUTE_LINE_COLORS,
  formatUtcTimestamp,
} from '../utils/riskColors'

function FitBounds({ routes }) {
  const map = useMap()

  useEffect(() => {
    if (!routes || routes.length === 0) return
    const allCoords = routes.flatMap((r) => (r.points || []).map((p) => [p.lat, p.lon]))
    if (allCoords.length === 0) return
    const bounds = L.latLngBounds(allCoords)
    map.fitBounds(bounds, { padding: [36, 36] })
  }, [map, routes])

  return null
}

function FocusCheckpoint({ checkpoint }) {
  const map = useMap()

  useEffect(() => {
    if (!checkpoint) return
    map.panTo([checkpoint.lat, checkpoint.lon], { animate: true })
  }, [map, checkpoint])

  return null
}

export default function RouteMap({
  routes = [],
  originTimezone,
  selectedRouteId,
  onSelectRoute,
  selectedCheckpointIndex,
  onSelectCheckpoint,
  children,
}) {
  const selectedRoute = routes.find((r) => r.route_id === selectedRouteId) || routes[0]
  const focusedCheckpoint =
    selectedRoute?.checkpoints?.find((c) => c.index === selectedCheckpointIndex) || null

  return (
    <MapContainer
      center={[39.8283, -98.5795]}
      zoom={4}
      className="leaflet-map"
      scrollWheelZoom
    >
      <TileLayer
        attribution="&copy; OpenStreetMap contributors"
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
      />

      <FitBounds routes={routes} />
      <FocusCheckpoint checkpoint={focusedCheckpoint} />

      {children}

      {routes.map((route, idx) => {
        const isSelected = route.route_id === selectedRoute?.route_id
        const isUnsafe = route.safety_status === 'NO_TRAVEL'
        const baseColor = isUnsafe
          ? '#991b1b'
          : ROUTE_LINE_COLORS[idx % ROUTE_LINE_COLORS.length]

        const positions = (route.points || []).map((p) => [p.lat, p.lon])
        return (
          <Polyline
            key={route.route_id}
            positions={positions}
            pathOptions={{
              color: baseColor,
              weight: isSelected ? 6 : 4,
              opacity: isSelected ? 0.92 : 0.45,
              dashArray: isUnsafe ? '8 8' : undefined,
            }}
            eventHandlers={{
              click: () => onSelectRoute(route.route_id),
            }}
          />
        )
      })}

      {(selectedRoute?.checkpoints || []).map((cp) => {
        const fillColor = CHECKPOINT_COLORS[cp.risk_status] || CHECKPOINT_COLORS.UNAVAILABLE
        const isFocused = cp.index === selectedCheckpointIndex

        return (
          <CircleMarker
            key={`${selectedRoute.route_id}-${cp.index}`}
            center={[cp.lat, cp.lon]}
            radius={isFocused ? 9 : cp.is_origin || cp.is_destination ? 8 : 6}
            pathOptions={{
              color: '#0f172a',
              weight: isFocused ? 3 : 1.5,
              fillColor,
              fillOpacity: 0.95,
            }}
            eventHandlers={{
              click: () => onSelectCheckpoint(cp.index),
            }}
          >
            <Popup>
              <div className="map-popup">
                <strong>
                  Mile {cp.mile_marker.toFixed(1)} — {cp.risk_status}
                </strong>
                <div>ETA: {formatUtcTimestamp(cp.eta_utc, originTimezone)}</div>
                <div>Segment span: {cp.segment_miles.toFixed(1)} mi</div>
                {cp.weather_available ? (
                  <>
                    <div>Wind: {cp.wind_mph.toFixed(1)} mph</div>
                    <div>Rain: {cp.rain_in_hr.toFixed(2)} in/hr</div>
                    <div>Snow: {cp.snow_in_hr.toFixed(2)} in/hr</div>
                  </>
                ) : (
                  <div>Weather: Unavailable</div>
                )}
                <div className="popup-reasons">{(cp.triggered_by || []).join('; ')}</div>
              </div>
            </Popup>
          </CircleMarker>
        )
      })}
    </MapContainer>
  )
}
