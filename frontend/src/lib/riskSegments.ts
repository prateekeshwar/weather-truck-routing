import type { RouteResult } from '@/types'
import { RISK_COLORS, UNKNOWN_COLOR } from '@/constants'

const EARTH_MILES = 3958.7613
const rad = (d: number) => (d * Math.PI) / 180

function haversine(a: [number, number], b: [number, number]) {
  const dLat = rad(b[1] - a[1])
  const dLon = rad(b[0] - a[0])
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a[1])) * Math.cos(rad(b[1])) * Math.sin(dLon / 2) ** 2
  return 2 * EARTH_MILES * Math.asin(Math.sqrt(h))
}

export interface SegmentCollection {
  type: 'FeatureCollection'
  features: {
    type: 'Feature'
    properties: { color: string; level: number }
    geometry: { type: 'LineString'; coordinates: [number, number][] }
  }[]
}

/** One line piece per checkpoint, coloured by that checkpoint's risk. */
export function riskSegments(route: RouteResult): SegmentCollection {
  const coords = route.geometry.coordinates
  const cum = [0]
  for (let i = 1; i < coords.length; i++) cum.push(cum[i - 1] + haversine(coords[i - 1], coords[i]))

  const cps = route.checkpoints
  const features: SegmentCollection['features'] = []
  let start = 0
  for (let i = 0; i < cps.length; i++) {
    const boundary = i === cps.length - 1 ? Infinity : (cps[i].mile + cps[i + 1].mile) / 2
    let end = start
    while (end < coords.length - 1 && cum[end] < boundary) end++
    if (end > start) {
      const risk = cps[i].risk
      features.push({
        type: 'Feature',
        properties: { color: risk ? RISK_COLORS[risk.level] : UNKNOWN_COLOR, level: risk ? risk.level : -1 },
        geometry: { type: 'LineString', coordinates: coords.slice(start, end + 1) },
      })
    }
    start = end
  }
  return { type: 'FeatureCollection', features }
}