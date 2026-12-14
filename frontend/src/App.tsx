import { useEffect, useState } from 'react'

type Hour = { time: string; wind_mph: number; rain_in: number; snow_in: number }

export default function App() {
  const [hours, setHours] = useState<Hour[]>([])
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    fetch('/api/sample-weather/')
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((d) => setHours(d.hours))
      .catch((e) => setError(e.message))
  }, [])

  return (
    <div style={{ padding: 24, fontFamily: 'system-ui' }}>
      <h1>Weather-Aware Truck Routing</h1>
      {error && <p style={{ color: 'crimson' }}>Error: {error}</p>}
      <table>
        <thead>
          <tr><th>Time</th><th>Wind (mph)</th><th>Rain (in/hr)</th><th>Snow (in/hr)</th></tr>
        </thead>
        <tbody>
          {hours.map((h) => (
            <tr key={h.time}>
              <td>{h.time}</td><td>{h.wind_mph}</td><td>{h.rain_in}</td><td>{h.snow_in}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}