import type { AnalyzeRequest, AnalyzeResponse, HeatmapResponse, PlaceValue } from './types'

function cleanPlace(p: PlaceValue) {
  const out: PlaceValue = { label: p.label.trim() }
  if (p.lat !== undefined && p.lon !== undefined) {
    out.lat = p.lat
    out.lon = p.lon
  }
  return out
}

function buildPayload(req: AnalyzeRequest) {
  return JSON.stringify({
    ...req,
    origin: cleanPlace(req.origin),
    destination: cleanPlace(req.destination),
  })
}

// DRF returns field errors like {departure_time: ["..."]}; service errors are {error: "..."}.
function errorMessage(body: unknown, status: number): string {
  if (body && typeof body === 'object') {
    const b = body as Record<string, unknown>
    if (typeof b.error === 'string') return b.error
    const parts = Object.entries(b).map(([k, v]) => {
      const text = Array.isArray(v) ? v.join(' ') : typeof v === 'string' ? v : JSON.stringify(v)
      return `${k.replace(/_/g, ' ')}: ${text}`
    })
    if (parts.length) return parts.join(' | ')
  }
  return `Request failed (HTTP ${status})`
}

async function postJson<T>(url: string, req: AnalyzeRequest): Promise<T> {
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: buildPayload(req),
  })
  const body = await res.json().catch(() => null)
  if (!res.ok) throw new Error(errorMessage(body, res.status))
  return body as T
}

export function analyze(req: AnalyzeRequest): Promise<AnalyzeResponse> {
  return postJson<AnalyzeResponse>('/api/analyze/', req)
}

export function fetchHeatmap(req: AnalyzeRequest): Promise<HeatmapResponse> {
  return postJson<HeatmapResponse>('/api/heatmap/', req)
}