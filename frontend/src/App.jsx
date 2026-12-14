import { useState } from 'react'
import apiClient from './api/client'
import CheckpointDrawer from './components/CheckpointDrawer'
import ForecastSlider from './components/ForecastSlider'
import HeatmapLayer from './components/HeatmapLayer'
import RouteForm from './components/RouteForm'
import RouteMap from './components/RouteMap'
import RouteSummaryList from './components/RouteSummaryList'

export default function App() {
  const [analysis, setAnalysis] = useState(null)
  const [selectedRouteId, setSelectedRouteId] = useState(null)
  const [selectedCheckpointIndex, setSelectedCheckpointIndex] = useState(null)
  const [heatmapEnabled, setHeatmapEnabled] = useState(true)
  const [hourOffset, setHourOffset] = useState(0)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)

  const handleAnalyze = async (payload) => {
    setLoading(true)
    setError(null)
    try {
      const res = await apiClient.post('/routes/analyze/', payload)
      const data = res.data
      setAnalysis(data)
      setSelectedRouteId(
        data.recommended_route_id || data.routes?.[0]?.route_id || null,
      )
      setSelectedCheckpointIndex(null)
      setHourOffset(0)
    } catch (err) {
      const detail =
        err.response?.data?.detail ||
        (err.response?.data && JSON.stringify(err.response.data)) ||
        err.message
      setError(detail)
    } finally {
      setLoading(false)
    }
  }

  const routes = analysis?.routes || []
  const selectedRoute =
    routes.find((r) => r.route_id === selectedRouteId) || routes[0] || null
  const activeFrame = selectedRoute?.heatmap?.frames?.[hourOffset] || null

  return (
    <div className="app-shell">
      <header className="top-bar">
        <div>
          <h1>Spotter Weather-Aware Truck Routing</h1>
          <p>
            Commercial truck route analysis with timed weather checkpoints, load-weight risk
            thresholds, and 0–48h forecast heatmap.
          </p>
        </div>
      </header>

      <div className="workspace-grid">
        <aside className="sidebar">
          <RouteForm onSubmit={handleAnalyze} loading={loading} />

          {error && (
            <div className="error-banner" role="alert">
              <strong>Analysis Error:</strong> {error}
            </div>
          )}

          <RouteSummaryList
            analysis={analysis}
            originTimezone={analysis?.origin_timezone}
            selectedRouteId={selectedRoute?.route_id}
            onSelectRoute={(id) => {
              setSelectedRouteId(id)
              setSelectedCheckpointIndex(null)
            }}
          />
        </aside>

        <section className="main-stage">
          <ForecastSlider
            heatmap={selectedRoute?.heatmap}
            routeName={selectedRoute?.name}
            originTimezone={analysis?.origin_timezone}
            enabled={heatmapEnabled}
            onToggle={setHeatmapEnabled}
            hourOffset={hourOffset}
            onChangeOffset={setHourOffset}
          />

          <div className="map-wrapper">
            <RouteMap
              routes={routes}
              originTimezone={analysis?.origin_timezone}
              selectedRouteId={selectedRoute?.route_id}
              onSelectRoute={(id) => {
                setSelectedRouteId(id)
                setSelectedCheckpointIndex(null)
              }}
              selectedCheckpointIndex={selectedCheckpointIndex}
              onSelectCheckpoint={setSelectedCheckpointIndex}
            >
              <HeatmapLayer enabled={heatmapEnabled} frame={activeFrame} />
            </RouteMap>
          </div>

          <CheckpointDrawer
            route={selectedRoute}
            originTimezone={analysis?.origin_timezone}
            selectedCheckpointIndex={selectedCheckpointIndex}
            onSelectCheckpoint={setSelectedCheckpointIndex}
          />
        </section>
      </div>
    </div>
  )
}
