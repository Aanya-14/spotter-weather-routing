import { useEffect } from 'react'
import { useMap } from 'react-leaflet'
import L from 'leaflet'
import { CHECKPOINT_COLORS } from '../utils/riskColors'

const HEATMAP_PANE_NAME = 'weatherHeatmapPane'

const TIER_OPACITY_BANDS = {
  Low: { min: 0.12, span: 0.16 },
  Moderate: { min: 0.48, span: 0.14 },
  High: { min: 0.56, span: 0.14 },
  Severe: { min: 0.64, span: 0.14 },
  'No Travel': { min: 0.72, span: 0.14 },
}

const ELEVATED_BORDER_COLORS = {
  Moderate: '#a16207',
  High: '#c2410c',
  Severe: '#991b1b',
  'No Travel': '#450a0a',
}

function clamp01(value) {
  if (!Number.isFinite(value)) return 0
  return Math.max(0, Math.min(1, value))
}

function safeNumber(value) {
  if (value === null || value === undefined || value === '') return null
  const num = Number(value)
  return Number.isFinite(num) && num >= 0 ? num : null
}

function computeWithinTierRatio(pt) {
  const wind = safeNumber(pt.wind_mph)
  const rain = safeNumber(pt.rain_in_hr)
  const snow = safeNumber(pt.snow_in_hr)

  const ratios = []
  switch (pt.risk_status) {
    case 'Low':
      if (wind !== null) ratios.push(wind / 25)
      if (rain !== null) ratios.push(rain / 0.1)
      if (snow !== null) ratios.push(snow / 0.5)
      break
    case 'Moderate':
      if (wind !== null) ratios.push((wind - 25) / 10)
      if (rain !== null) ratios.push((rain - 0.1) / 0.15)
      if (snow !== null) ratios.push((snow - 0.5) / 0.5)
      break
    case 'High':
      if (wind !== null) ratios.push((wind - 35) / 10)
      if (rain !== null) ratios.push((rain - 0.25) / 0.25)
      if (snow !== null) ratios.push((snow - 1.0) / 1.0)
      break
    case 'Severe':
      if (wind !== null) ratios.push((wind - 45) / 10)
      if (rain !== null) ratios.push((rain - 0.5) / 0.5)
      if (snow !== null) ratios.push((snow - 2.0) / 1.0)
      break
    case 'No Travel':
      if (wind !== null) ratios.push((wind - 45) / 25)
      if (rain !== null) ratios.push((rain - 1.0) / 1.0)
      if (snow !== null) ratios.push((snow - 3.0) / 2.0)
      break
    default:
      return 0
  }

  return ratios.length > 0 ? clamp01(Math.max(...ratios)) : 0
}

function getPointFillOpacity(pt) {
  const band = TIER_OPACITY_BANDS[pt.risk_status]
  if (!band) return 0.2
  const ratio = computeWithinTierRatio(pt)
  return Number((band.min + ratio * band.span).toFixed(3))
}

function formatMetric(value, decimals, unit) {
  const num = safeNumber(value)
  return num !== null ? `${num.toFixed(decimals)} ${unit}` : '—'
}

export default function HeatmapLayer({ enabled, frame, corridorRadiusMeters = 17500 }) {
  const map = useMap()

  useEffect(() => {
    if (!map) return undefined

    if (!map.getPane(HEATMAP_PANE_NAME)) {
      const pane = map.createPane(HEATMAP_PANE_NAME)
      pane.style.zIndex = '350'
      pane.style.pointerEvents = 'auto'
    }

    if (!enabled || !frame?.available || !frame?.points?.length) {
      return undefined
    }

    // Sort ascending by risk_score so higher-severity cells paint above Low cells.
    const sortedPoints = [...frame.points].sort(
      (a, b) => (a.risk_score || 0) - (b.risk_score || 0),
    )

    const group = L.layerGroup()
    for (const pt of sortedPoints) {
      const color = CHECKPOINT_COLORS[pt.risk_status] || CHECKPOINT_COLORS.UNAVAILABLE
      const fillOpacity = getPointFillOpacity(pt)
      const borderColor = ELEVATED_BORDER_COLORS[pt.risk_status] || null

      const circle = L.circle([pt.lat, pt.lon], {
        pane: HEATMAP_PANE_NAME,
        radius: corridorRadiusMeters,
        stroke: Boolean(borderColor),
        color: borderColor || undefined,
        weight: borderColor ? 1.5 : 0,
        opacity: borderColor ? 0.9 : 0,
        fillColor: color,
        fillOpacity,
      })

      circle.bindTooltip(
        `${pt.risk_status} (+${frame.hour_offset}h)<br/>Wind: ${formatMetric(
          pt.wind_mph,
          1,
          'mph',
        )} | Rain: ${formatMetric(pt.rain_in_hr, 2, 'in/hr')} | Snow: ${formatMetric(
          pt.snow_in_hr,
          2,
          'in/hr',
        )}`,
        { direction: 'top', sticky: true },
      )
      circle.addTo(group)
    }

    group.addTo(map)
    return () => {
      map.removeLayer(group)
    }
  }, [map, enabled, frame, corridorRadiusMeters])

  return null
}
