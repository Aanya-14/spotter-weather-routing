import { useEffect, useState } from 'react'
import apiClient from '../api/client'

function LocationAutocomplete({ id, label, value, onChange, placeholder }) {
  const [query, setQuery] = useState(typeof value === 'string' ? value : value?.label || '')
  const [suggestions, setSuggestions] = useState([])
  const [open, setOpen] = useState(false)

  useEffect(() => {
    const nextText = typeof value === 'string' ? value : value?.label || ''
    setQuery(nextText)
  }, [value])

  useEffect(() => {
    const trimmed = query.trim()
    if (trimmed.length < 2 || (typeof value === 'object' && value?.label === query)) {
      setSuggestions([])
      return
    }

    const timer = setTimeout(() => {
      apiClient
        .get('/geocode/', { params: { q: trimmed, limit: 5 } })
        .then((res) => {
          setSuggestions(res.data?.results || [])
          setOpen(true)
        })
        .catch(() => {
          setSuggestions([])
        })
    }, 300)

    return () => clearTimeout(timer)
  }, [query, value])

  const handleInputChange = (e) => {
    const text = e.target.value
    setQuery(text)
    onChange(text)
  }

  const handleSelect = (item) => {
    setQuery(item.label)
    setSuggestions([])
    setOpen(false)
    onChange({
      lat: item.lat,
      lon: item.lon,
      label: item.label,
      ...(item.timezone ? { timezone: item.timezone } : {}),
    })
  }

  return (
    <div className="field-group autocomplete-wrap">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        type="text"
        value={query}
        onChange={handleInputChange}
        onFocus={() => suggestions.length > 0 && setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 180)}
        placeholder={placeholder}
        required
      />
      {open && suggestions.length > 0 && (
        <ul className="autocomplete-list">
          {suggestions.map((item, idx) => (
            <li key={`${item.lat}-${item.lon}-${idx}`}>
              <button type="button" onMouseDown={() => handleSelect(item)}>
                {item.label}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function defaultLocalDatetime() {
  const now = new Date()
  now.setMinutes(0, 0, 0)
  now.setHours(now.getHours() + 1)
  const pad = (n) => String(n).padStart(2, '0')
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}T${pad(
    now.getHours(),
  )}:${pad(now.getMinutes())}`
}

export default function RouteForm({ onSubmit, loading }) {
  const [origin, setOrigin] = useState('')
  const [destination, setDestination] = useState('')
  const [departureLocal, setDepartureLocal] = useState(defaultLocalDatetime)
  const [cargoWeight, setCargoWeight] = useState('32000')
  const [grossWeight, setGrossWeight] = useState('')
  const [intervalMiles, setIntervalMiles] = useState(25)

  const handleSubmit = (e) => {
    e.preventDefault()
    if (!departureLocal) return

    const payload = {
      origin,
      destination,
      departure_time: departureLocal,
      cargo_load_weight_lb: Number(cargoWeight),
      checkpoint_interval_miles: Number(intervalMiles),
    }

    if (grossWeight.trim() !== '') {
      payload.gross_vehicle_weight_lb = Number(grossWeight)
    }

    onSubmit(payload)
  }

  return (
    <form className="route-form" onSubmit={handleSubmit}>
      <h2>Trip &amp; Load Parameters</h2>

      <LocationAutocomplete
        id="origin-input"
        label="Origin"
        value={origin}
        onChange={setOrigin}
        placeholder="e.g. Chicago, IL"
      />

      <LocationAutocomplete
        id="destination-input"
        label="Destination"
        value={destination}
        onChange={setDestination}
        placeholder="e.g. Denver, CO"
      />

      <div className="field-group">
        <label htmlFor="departure-input">Departure Date &amp; Time (Origin Local Time)</label>
        <input
          id="departure-input"
          type="datetime-local"
          value={departureLocal}
          onChange={(e) => setDepartureLocal(e.target.value)}
          required
        />
        <small className="field-hint">
          {typeof origin === 'object' && origin?.timezone
            ? `Interpreted in origin timezone: ${origin.timezone}`
            : 'Interpreted in the resolved origin local timezone.'}
        </small>
      </div>

      <div className="field-row">
        <div className="field-group">
          <label htmlFor="cargo-weight-input">Cargo Load Weight (lb)</label>
          <input
            id="cargo-weight-input"
            type="number"
            min="0"
            step="100"
            value={cargoWeight}
            onChange={(e) => setCargoWeight(e.target.value)}
            required
          />
        </div>

        <div className="field-group">
          <label htmlFor="interval-select">Checkpoint Spacing</label>
          <select
            id="interval-select"
            value={intervalMiles}
            onChange={(e) => setIntervalMiles(Number(e.target.value))}
          >
            <option value={10}>Every 10 miles</option>
            <option value={25}>Every 25 miles</option>
            <option value={50}>Every 50 miles</option>
          </select>
        </div>
      </div>

      <div className="field-group">
        <label htmlFor="gross-weight-input">Gross Vehicle Weight (lb, optional)</label>
        <input
          id="gross-weight-input"
          type="number"
          min="1"
          step="100"
          value={grossWeight}
          onChange={(e) => setGrossWeight(e.target.value)}
          placeholder="Leave blank if unknown"
        />
        <small className="field-hint">
          Optional total truck + trailer + cargo weight for TomTom bridge restrictions. No tare
          weight is assumed if left blank.
        </small>
      </div>

      <button type="submit" className="primary-btn" disabled={loading}>
        {loading ? 'Analyzing Routes & Weather...' : 'Analyze Truck Routes'}
      </button>
    </form>
  )
}
