export type PlaceValue = { label: string; lat?: number; lon?: number }

export interface AnalyzeRequest {
  origin: PlaceValue
  destination: PlaceValue
  departure_time: string // ISO 8601 (UTC)
  load_weight_lb: number
  interval_miles: 10 | 25 | 50
}

export interface RiskInfo { level: number; label: string }

export interface Checkpoint {
  index: number
  mile: number
  lon: number
  lat: number
  eta: string
  weather: { wind_mph: number; rain_in_hr: number; snow_in_hr: number; forecast_hour: string } | null
  risk: RiskInfo | null
  hazards: { wind: string; rain: string; snow: string } | null
  load_rule: string | null
}

export interface RouteResult {
  id: string
  name: string
  rank: number
  recommended: boolean
  geometry: { type: 'LineString'; coordinates: [number, number][] }
  summary: {
    distance_mi: number
    duration_s: number
    arrival_time: string
    miles_by_risk: Record<'low' | 'moderate' | 'high' | 'severe' | 'no_travel', number>
    unknown_miles: number
    avg_risk: number
    max_risk: string | null
  }
  checkpoints: Checkpoint[]
}

export interface AnalyzeResponse {
  request: { origin: PlaceValue; destination: PlaceValue; departure_time: string; load_weight_lb: number; interval_miles: number }
  routes: RouteResult[]
  recommended_route_id: string
  reasons: string[]
  warnings: string[]
}

export interface HeatmapFeature {
  type: 'Feature'
  geometry: { type: 'Point'; coordinates: [number, number] }
  properties: Record<string, number>
}

export interface HeatmapResponse {
  start: string
  hours: number
  point_count: number
  unknown_points: number
  geojson: {
    type: 'FeatureCollection'
    features: HeatmapFeature[]
  }
  telemetry?: ([number, number, number, number] | null)[][]
}