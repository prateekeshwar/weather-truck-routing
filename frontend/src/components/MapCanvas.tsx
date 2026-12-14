import { useEffect, useRef, useState } from 'react'
import * as maplibregl from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import maplibreglWorkerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url'
import HeatmapControls from '@/components/HeatmapControls'
import { riskSegments } from '@/lib/riskSegments'
import { RISK_COLORS, RISK_LABELS, ROUTE_COLORS, UNKNOWN_COLOR } from '@/constants'
import type { AnalyzeResponse, Checkpoint, HeatmapResponse, RouteResult } from '@/types'

// Vite bundles/serves assets outside node_modules/maplibre-gl/dist, so MapLibre's
// import.meta.url auto-detection for maplibre-gl-worker.mjs breaks without an explicit URL.
maplibregl.setWorkerUrl(maplibreglWorkerUrl)

const STYLE_URL = 'https://tiles.openfreemap.org/styles/liberty'
const LINE_LAYOUT = { 'line-cap': 'round', 'line-join': 'round' } as const
const HEATMAP_SRC = 'corridor-heatmap'
const HEATMAP_LAYER = 'corridor-heatmap-layer'
const HEATMAP_DOTS_LAYER = 'corridor-heatmap-dots'
const ROUTE_LAYER_PREFIXES = ['casing-', 'risk-casing', 'checkpoints']

function sampleRouteCoords(coords: [number, number][], maxSamples = 40): [number, number][] {
  if (coords.length <= maxSamples) return coords
  const out: [number, number][] = []
  for (let i = 0; i < maxSamples; i++) {
    const idx = Math.floor((i / (maxSamples - 1)) * (coords.length - 1))
    out.push(coords[idx])
  }
  return out
}

function sqDist(a: [number, number], b: [number, number]): number {
  const dx = a[0] - b[0]
  const dy = a[1] - b[1]
  return dx * dx + dy * dy
}

/** Place each route pill where that route diverges most from other routes and placed pills. */
function chooseRouteLabelPoints(routes: RouteResult[]): Map<string, [number, number]> {
  const sampled = routes.map((r) => sampleRouteCoords(r.geometry.coordinates))
  const placed: [number, number][] = []
  const out = new Map<string, [number, number]>()

  routes.forEach((r, idx) => {
    const coords = r.geometry.coordinates
    if (coords.length < 2) return
    const start = Math.floor(coords.length * 0.14)
    const end = Math.max(start + 1, Math.floor(coords.length * 0.86))
    const step = Math.max(1, Math.floor((end - start) / 36))

    let bestPt = coords[Math.floor(coords.length * (0.25 + idx * 0.25))] ?? coords[0]
    let bestScore = -1

    for (let i = start; i <= end; i += step) {
      const pt = coords[i]
      let minOther = Infinity
      for (let j = 0; j < sampled.length; j++) {
        if (j === idx) continue
        for (const otherPt of sampled[j]) {
          const d = sqDist(pt, otherPt)
          if (d < minOther) minOther = d
        }
      }
      if (!Number.isFinite(minOther)) minOther = 0

      let minPlaced = Infinity
      for (const p of placed) {
        const d = sqDist(pt, p)
        if (d < minPlaced) minPlaced = d
      }
      if (!Number.isFinite(minPlaced)) minPlaced = 1

      const score = Math.sqrt(minOther) + Math.sqrt(minPlaced) * 1.5
      if (score > bestScore) {
        bestScore = score
        bestPt = pt
      }
    }

    placed.push(bestPt)
    out.set(r.id, bestPt)
  })

  return out
}

const fmtDuration = (s: number) => `${Math.floor(s / 3600)}h ${Math.round((s % 3600) / 60)}m`
const fmtTime = (iso: string) =>
  new Date(iso).toLocaleString([], { weekday: 'short', hour: 'numeric', minute: '2-digit' })

function buildHeatmapGeoJson(heatmap: HeatmapResponse): HeatmapResponse['geojson'] {
  return {
    type: 'FeatureCollection',
    features: heatmap.geojson.features.map((f, idx) => {
      const props: Record<string, number> = { ...f.properties }
      const frames = heatmap.telemetry?.[idx]
      if (frames) {
        for (let h = 0; h < frames.length; h++) {
          const entry = frames[h]
          if (entry) {
            props[`i${h}`] = entry[0]
            props[`w${h}`] = entry[1]
            props[`r${h}`] = entry[2]
            props[`s${h}`] = entry[3]
          }
        }
      }
      return {
        type: 'Feature',
        geometry: f.geometry,
        properties: props,
      }
    }),
  }
}

function heatmapWeightExpr(hour: number): maplibregl.ExpressionSpecification {
  const iKey = `i${hour}`
  const rKey = String(hour)
  return [
    'coalesce',
    ['get', iKey],
    ['match', ['get', rKey], 0, 0.16, 1, 0.48, 2, 0.68, 3, 0.85, 4, 1.0, 0],
  ]
}

function heatmapFilterExpr(hour: number): maplibregl.FilterSpecification {
  return ['>=', ['get', String(hour)], 0]
}

function checkpointPopupContent(routeName: string, c: Checkpoint): HTMLElement {
  const el = document.createElement('div')
  el.className = 'grid gap-1 text-xs text-neutral-900'
  const add = (text: string, cls = '') => {
    const d = document.createElement('div')
    d.className = cls
    d.textContent = text
    el.appendChild(d)
    return d
  }
  add(`${routeName} · mile ${c.mile.toFixed(0)}`, 'font-semibold')
  add(`ETA ${fmtTime(c.eta)}`)
  if (c.weather && c.risk) {
    const badge = add(c.risk.label, 'w-fit rounded px-1.5 py-0.5 text-white font-medium')
    badge.style.background = RISK_COLORS[c.risk.level]
    add(`Wind ${c.weather.wind_mph} mph · Rain ${c.weather.rain_in_hr} in/hr · Snow ${c.weather.snow_in_hr} in/hr`)
    if (c.hazards) {
      add(
        `Hazards — Wind: ${c.hazards.wind}, Rain: ${c.hazards.rain}, Snow: ${c.hazards.snow}`,
        'text-[11px] text-neutral-600',
      )
    }
    if (c.load_rule) add(c.load_rule, 'font-medium text-red-700')
  } else {
    add('No forecast available')
  }
  return el
}

function routePopupContent(r: RouteResult): HTMLElement {
  const el = document.createElement('div')
  el.className = 'grid gap-1 text-xs text-neutral-900'
  const add = (text: string, cls = '') => {
    const d = document.createElement('div')
    d.className = cls
    d.textContent = text
    el.appendChild(d)
    return d
  }
  const s = r.summary
  add(`${r.name} (#${r.rank}${r.recommended ? ' · Recommended' : ''})`, 'font-semibold')
  add(`${s.distance_mi.toFixed(0)} mi · ${fmtDuration(s.duration_s)} · arrives ${fmtTime(s.arrival_time)}`)
  add(
    `Low ${s.miles_by_risk.low.toFixed(0)} · Mod ${s.miles_by_risk.moderate.toFixed(0)} · High ${s.miles_by_risk.high.toFixed(0)} · Sev ${s.miles_by_risk.severe.toFixed(0)} · No Travel ${s.miles_by_risk.no_travel.toFixed(0)} mi`,
    'text-[11px] text-neutral-700',
  )
  add(`Avg risk: ${s.avg_risk.toFixed(2)} / 4${s.max_risk ? ` · Max: ${s.max_risk}` : ''}`, 'text-[11px] text-neutral-600')
  return el
}

function endpointPopupContent(title: string, label: string, subtitle: string): HTMLElement {
  const el = document.createElement('div')
  el.className = 'grid gap-0.5 text-xs text-neutral-900'
  const add = (text: string, cls = '') => {
    const d = document.createElement('div')
    d.className = cls
    d.textContent = text
    el.appendChild(d)
  }
  add(title, 'font-semibold')
  add(label)
  add(subtitle, 'text-neutral-600')
  return el
}

function endpointMarkerEl(tag: 'A' | 'B', bg: string): HTMLElement {
  const el = document.createElement('div')
  el.className =
    'flex size-7 items-center justify-center rounded-full border-2 border-white text-xs font-bold text-white shadow-md cursor-pointer'
  el.style.background = bg
  el.textContent = tag
  return el
}

function Legend() {
  return (
    <div className="absolute top-3 left-3 z-10 rounded-lg border bg-background/95 p-3 text-xs shadow backdrop-blur">
      <div className="mb-1.5 font-semibold">Weather risk</div>
      <div className="grid gap-1">
        {RISK_LABELS.map((l, i) => (
          <div key={l} className="flex items-center gap-2">
            <span className="h-1.5 w-5 rounded-full" style={{ background: RISK_COLORS[i] }} />
            {l}
          </div>
        ))}
        <div className="flex items-center gap-2">
          <span className="h-1.5 w-5 rounded-full" style={{ background: UNKNOWN_COLOR }} />
          No forecast
        </div>
      </div>
    </div>
  )
}

interface Props {
  data: AnalyzeResponse | null
  heatmap: HeatmapResponse | null
  heatmapLoading: boolean
  heatmapError: string | null
  selectedId: string | null
  onSelect: (id: string) => void
}

export default function MapCanvas({
  data,
  heatmap,
  heatmapLoading,
  heatmapError,
  selectedId,
  onSelect,
}: Props) {
  const box = useRef<HTMLDivElement>(null)
  const [map, setMap] = useState<maplibregl.Map | null>(null)
  const [heatmapVisible, setHeatmapVisible] = useState(true)
  const [playback, setPlayback] = useState<{ target: HeatmapResponse | null; hour: number; playing: boolean }>({
    target: null,
    hour: 0,
    playing: false,
  })
  const heatmapHour = playback.target === heatmap ? playback.hour : 0
  const playing = playback.target === heatmap ? playback.playing : false

  const onSelectRef = useRef(onSelect)
  useEffect(() => {
    onSelectRef.current = onSelect
  })

  const activePopupRef = useRef<maplibregl.Popup | null>(null)
  const showPopup = (m: maplibregl.Map, p: maplibregl.Popup) => {
    activePopupRef.current?.remove()
    activePopupRef.current = p.addTo(m)
  }

  useEffect(() => {
    activePopupRef.current?.remove()
    activePopupRef.current = null
  }, [data])

  // Advance forecast hour smoothly while playing.
  useEffect(() => {
    if (!playing || !heatmap || !heatmapVisible) return
    const maxHour = Math.max(0, heatmap.hours - 1)
    if (maxHour === 0) return
    const id = window.setInterval(() => {
      setPlayback((prev) => {
        const cur = prev.target === heatmap ? prev.hour : 0
        return { target: heatmap, hour: cur >= maxHour ? 0 : cur + 1, playing: true }
      })
    }, 450)
    return () => window.clearInterval(id)
  }, [playing, heatmap, heatmapVisible])

  const heatmapHourRef = useRef(heatmapHour)
  useEffect(() => {
    heatmapHourRef.current = heatmapHour
  })

  // Add/remove the corridor heatmap layer independently of route selection changes.
  useEffect(() => {
    if (!map || !heatmap) return

    // Place heatmap underneath any route casings/checkpoints already on the map.
    const beforeId = map
      .getStyle()
      ?.layers?.find((l) => ROUTE_LAYER_PREFIXES.some((p) => l.id === p || l.id.startsWith(p)))?.id

    map.addSource(HEATMAP_SRC, {
      type: 'geojson',
      data: buildHeatmapGeoJson(heatmap),
    })
    map.addLayer(
      {
        id: HEATMAP_LAYER,
        type: 'heatmap',
        source: HEATMAP_SRC,
        layout: {
          visibility: heatmapVisible ? 'visible' : 'none',
        },
        filter: heatmapFilterExpr(heatmapHour),
        paint: {
          'heatmap-weight': heatmapWeightExpr(heatmapHour),
          'heatmap-intensity': ['interpolate', ['linear'], ['zoom'], 3, 2.2, 6, 2.6, 10, 3.0],
          'heatmap-radius': ['interpolate', ['linear'], ['zoom'], 3, 38, 6, 58, 9, 78, 11, 96],
          'heatmap-opacity': 0.84,
          'heatmap-color': [
            'interpolate',
            ['linear'],
            ['heatmap-density'],
            0,
            'rgba(56, 189, 248, 0)',
            0.08,
            'rgba(56, 189, 248, 0.45)',
            0.26,
            'rgba(16, 185, 129, 0.66)',
            0.44,
            'rgba(234, 179, 8, 0.82)',
            0.64,
            'rgba(249, 115, 22, 0.88)',
            0.82,
            'rgba(239, 68, 68, 0.92)',
            1.0,
            'rgba(127, 29, 29, 0.96)',
          ],
        },
      },
      beforeId,
    )
    map.addLayer(
      {
        id: HEATMAP_DOTS_LAYER,
        type: 'circle',
        source: HEATMAP_SRC,
        layout: {
          visibility: heatmapVisible ? 'visible' : 'none',
        },
        filter: heatmapFilterExpr(heatmapHour),
        paint: {
          'circle-radius': ['interpolate', ['linear'], ['zoom'], 3, 5, 7, 8.5, 11, 11],
          'circle-opacity': 0.72,
          'circle-stroke-color': '#ffffff',
          'circle-stroke-width': 1,
          'circle-color': [
            'interpolate',
            ['linear'],
            heatmapWeightExpr(heatmapHour),
            0.14,
            '#38bdf8',
            0.32,
            '#10b981',
            0.48,
            '#eab308',
            0.66,
            '#f97316',
            0.84,
            '#ef4444',
            1.0,
            '#7f1d1d',
          ],
        },
      },
      beforeId,
    )

    let hoverPopup: maplibregl.Popup | null = null
    const onDotMove = (e: maplibregl.MapLayerMouseEvent) => {
      const f = e.features?.[0]
      if (!f || f.geometry.type !== 'Point') return
      const h = heatmapHourRef.current
      const props = f.properties as Record<string, unknown> | undefined
      const riskLevel = Number(props?.[String(h)] ?? -1)
      if (riskLevel < 0) return
      const wind = props?.[`w${h}`]
      const rain = props?.[`r${h}`]
      const snow = props?.[`s${h}`]
      const frameTime = new Date(new Date(heatmap.start).getTime() + h * 3_600_000)

      const el = document.createElement('div')
      el.className = 'grid gap-0.5 text-xs text-neutral-900'
      const title = document.createElement('div')
      title.className = 'font-semibold'
      title.textContent = `Corridor +${h}h · ${fmtTime(frameTime.toISOString())}`
      el.appendChild(title)

      const badge = document.createElement('div')
      badge.className = 'w-fit rounded px-1.5 py-0.5 text-[11px] font-medium text-white'
      badge.style.background = RISK_COLORS[riskLevel] ?? UNKNOWN_COLOR
      badge.textContent = RISK_LABELS[riskLevel] ?? 'Unknown'
      el.appendChild(badge)

      if (wind !== undefined) {
        const stats = document.createElement('div')
        stats.textContent = `Wind ${wind} mph · Rain ${rain ?? 0} in/hr · Snow ${snow ?? 0} in/hr`
        el.appendChild(stats)
      }

      hoverPopup?.remove()
      hoverPopup = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 10 })
        .setLngLat(f.geometry.coordinates as [number, number])
        .setDOMContent(el)
        .addTo(map)
    }
    const onDotLeave = () => {
      hoverPopup?.remove()
      hoverPopup = null
    }
    map.on('mousemove', HEATMAP_DOTS_LAYER, onDotMove)
    map.on('mouseleave', HEATMAP_DOTS_LAYER, onDotLeave)

    return () => {
      try {
        hoverPopup?.remove()
        map.off('mousemove', HEATMAP_DOTS_LAYER, onDotMove)
        map.off('mouseleave', HEATMAP_DOTS_LAYER, onDotLeave)
        if (map.getLayer(HEATMAP_DOTS_LAYER)) map.removeLayer(HEATMAP_DOTS_LAYER)
        if (map.getLayer(HEATMAP_LAYER)) map.removeLayer(HEATMAP_LAYER)
        if (map.getSource(HEATMAP_SRC)) map.removeSource(HEATMAP_SRC)
      } catch {
        /* map already disposed */
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- hour/visibility updates happen without tearing down the source
  }, [map, heatmap])

  // Scrub forecast frame & visibility in-place with zero refetch or source rebuild.
  useEffect(() => {
    if (!map || !heatmap || !map.getLayer(HEATMAP_LAYER)) return
    const vis = heatmapVisible ? 'visible' : 'none'
    const filter = heatmapFilterExpr(heatmapHour)
    const weight = heatmapWeightExpr(heatmapHour)
    map.setLayoutProperty(HEATMAP_LAYER, 'visibility', vis)
    map.setFilter(HEATMAP_LAYER, filter)
    map.setPaintProperty(HEATMAP_LAYER, 'heatmap-weight', weight)

    if (map.getLayer(HEATMAP_DOTS_LAYER)) {
      map.setLayoutProperty(HEATMAP_DOTS_LAYER, 'visibility', vis)
      map.setFilter(HEATMAP_DOTS_LAYER, filter)
      map.setPaintProperty(HEATMAP_DOTS_LAYER, 'circle-color', [
        'interpolate',
        ['linear'],
        weight,
        0.14,
        '#38bdf8',
        0.32,
        '#10b981',
        0.48,
        '#eab308',
        0.66,
        '#f97316',
        0.84,
        '#ef4444',
        1.0,
        '#7f1d1d',
      ])
    }
  }, [map, heatmap, heatmapHour, heatmapVisible])

  // 3. Draw routes, checkpoints, endpoints and summary labels.
  useEffect(() => {
    if (!map || !data) return
    const layerIds: string[] = []
    const sourceIds: string[] = []
    const markers: maplibregl.Marker[] = []

    const selected = data.routes.find((r) => r.id === selectedId)
    const alternates = data.routes.filter((r) => r.id !== selectedId)
    const altLayers = alternates.map((r) => `line-${r.id}`)
    const interactiveRouteLayers = selected ? [...altLayers, 'risk-line'] : altLayers

    // 3a. alternative routes: thinner, in their card colour, with a white casing
    for (const r of alternates) {
      const src = `src-${r.id}`
      map.addSource(src, { type: 'geojson', data: { type: 'Feature', properties: {}, geometry: r.geometry } })
      map.addLayer({
        id: `casing-${r.id}`,
        type: 'line',
        source: src,
        layout: LINE_LAYOUT,
        paint: { 'line-color': '#ffffff', 'line-width': 8, 'line-opacity': 0.9 },
      })
      map.addLayer({
        id: `line-${r.id}`,
        type: 'line',
        source: src,
        layout: LINE_LAYOUT,
        paint: { 'line-color': ROUTE_COLORS[r.id] ?? '#64748b', 'line-width': 5, 'line-opacity': 0.9 },
      })
      sourceIds.push(src)
      layerIds.push(`casing-${r.id}`, `line-${r.id}`)
    }

    // 3b. selected route: thick, coloured by weather risk, drawn on top
    if (selected) {
      map.addSource('risk', { type: 'geojson', data: riskSegments(selected) })
      map.addLayer({
        id: 'risk-casing',
        type: 'line',
        source: 'risk',
        layout: LINE_LAYOUT,
        paint: { 'line-color': '#ffffff', 'line-width': 10 },
      })
      map.addLayer({
        id: 'risk-line',
        type: 'line',
        source: 'risk',
        layout: LINE_LAYOUT,
        paint: { 'line-color': ['get', 'color'], 'line-width': 7 },
      })
      sourceIds.push('risk')
      layerIds.push('risk-casing', 'risk-line')
    }

    // 3c. checkpoints for every route
    map.addSource('checkpoints', {
      type: 'geojson',
      data: {
        type: 'FeatureCollection',
        features: data.routes.flatMap((r) =>
          r.checkpoints.map((c) => ({
            type: 'Feature' as const,
            geometry: { type: 'Point' as const, coordinates: [c.lon, c.lat] },
            properties: {
              routeId: r.id,
              index: c.index,
              selected: r.id === selectedId,
              color: c.risk ? RISK_COLORS[c.risk.level] : UNKNOWN_COLOR,
            },
          })),
        ),
      },
    })
    map.addLayer({
      id: 'checkpoints',
      type: 'circle',
      source: 'checkpoints',
      layout: { 'circle-sort-key': ['case', ['get', 'selected'], 1, 0] },
      paint: {
        'circle-radius': ['case', ['get', 'selected'], 6, 3.5],
        'circle-color': ['get', 'color'],
        'circle-stroke-color': '#ffffff',
        'circle-stroke-width': ['case', ['get', 'selected'], 2, 1],
        'circle-opacity': ['case', ['get', 'selected'], 1, 0.8],
      },
    })
    sourceIds.push('checkpoints')
    layerIds.push('checkpoints')

    // 3d. origin & destination pins
    const refRoute = selected ?? data.routes[0]
    if (refRoute && refRoute.geometry.coordinates.length >= 2) {
      const startCoord = refRoute.geometry.coordinates[0]
      const endCoord = refRoute.geometry.coordinates[refRoute.geometry.coordinates.length - 1]
      const originLngLat: [number, number] =
        data.request.origin.lon !== undefined && data.request.origin.lat !== undefined
          ? [data.request.origin.lon, data.request.origin.lat]
          : startCoord
      const destLngLat: [number, number] =
        data.request.destination.lon !== undefined && data.request.destination.lat !== undefined
          ? [data.request.destination.lon, data.request.destination.lat]
          : endCoord

      const originMarker = new maplibregl.Marker({ element: endpointMarkerEl('A', '#16a34a'), anchor: 'center' })
        .setLngLat(originLngLat)
        .setPopup(
          new maplibregl.Popup({ offset: 14, maxWidth: '260px' }).setDOMContent(
            endpointPopupContent('Origin', data.request.origin.label, `Departs ${fmtTime(data.request.departure_time)}`),
          ),
        )
        .addTo(map)

      const destMarker = new maplibregl.Marker({ element: endpointMarkerEl('B', '#dc2626'), anchor: 'center' })
        .setLngLat(destLngLat)
        .setPopup(
          new maplibregl.Popup({ offset: 14, maxWidth: '260px' }).setDOMContent(
            endpointPopupContent(
              'Destination',
              data.request.destination.label,
              `ETA (${refRoute.name}): ${fmtTime(refRoute.summary.arrival_time)}`,
            ),
          ),
        )
        .addTo(map)

      markers.push(originMarker, destMarker)
    }

    // Place each route's summary pill where its geometry separates from the other routes.
    const labelPoints = chooseRouteLabelPoints(data.routes)
    data.routes.forEach((r) => {
      const at = labelPoints.get(r.id) ?? r.geometry.coordinates[0]
      if (!at) return
      const el = document.createElement('button')
      el.type = 'button'
      const isSel = r.id === selectedId
      el.className =
        'cursor-pointer whitespace-nowrap rounded-full border-2 px-2.5 py-1 text-xs font-semibold shadow-md transition hover:scale-105 ' +
        (isSel ? 'z-10 bg-neutral-900 text-white' : 'bg-white text-neutral-800')
      el.style.borderColor = ROUTE_COLORS[r.id] ?? '#64748b'
      el.textContent = `${r.recommended ? '★ ' : ''}${fmtDuration(r.summary.duration_s)} · ${r.summary.distance_mi.toFixed(0)} mi`
      el.title = `${r.name}: ${r.summary.distance_mi.toFixed(0)} mi, max risk ${r.summary.max_risk ?? 'Unknown'}`
      el.addEventListener('click', (ev) => {
        ev.stopPropagation()
        showPopup(
          map,
          new maplibregl.Popup({ maxWidth: '300px' })
            .setLngLat(at)
            .setDOMContent(routePopupContent(r)),
        )
        if (r.id !== selectedId) onSelectRef.current(r.id)
      })
      markers.push(new maplibregl.Marker({ element: el, anchor: 'center' }).setLngLat(at).addTo(map))
    })

    const onClick = (e: maplibregl.MapMouseEvent) => {
      const cpHit = map.queryRenderedFeatures(e.point, { layers: ['checkpoints'] })[0]
      if (cpHit) {
        const route = data.routes.find((r) => r.id === cpHit.properties?.routeId)
        const cp = route?.checkpoints[Number(cpHit.properties?.index)]
        if (route && cp) {
          showPopup(
            map,
            new maplibregl.Popup({ maxWidth: '280px' })
              .setLngLat([cp.lon, cp.lat])
              .setDOMContent(checkpointPopupContent(route.name, cp)),
          )
        }
        return
      }
      if (!interactiveRouteLayers.length) return
      const pad = 8
      const hit = map.queryRenderedFeatures(
        [
          [e.point.x - pad, e.point.y - pad],
          [e.point.x + pad, e.point.y + pad],
        ],
        { layers: interactiveRouteLayers },
      )[0]
      if (!hit) return
      const rid = hit.layer.id === 'risk-line' ? selectedId : hit.layer.id.slice('line-'.length)
      const clickedRoute = data.routes.find((r) => r.id === rid)
      if (!clickedRoute) return
      showPopup(
        map,
        new maplibregl.Popup({ maxWidth: '300px' })
          .setLngLat(e.lngLat)
          .setDOMContent(routePopupContent(clickedRoute)),
      )
      if (rid && rid !== selectedId) onSelectRef.current(rid)
    }
    const onMove = (e: maplibregl.MapMouseEvent) => {
      const hit =
        map.queryRenderedFeatures(e.point, { layers: ['checkpoints', ...interactiveRouteLayers] }).length > 0
      map.getCanvas().style.cursor = hit ? 'pointer' : ''
    }
    map.on('click', onClick)
    map.on('mousemove', onMove)

    return () => {
      try {
        map.off('click', onClick)
        map.off('mousemove', onMove)
        markers.forEach((m) => m.remove())
        layerIds.forEach((id) => map.getLayer(id) && map.removeLayer(id))
        sourceIds.forEach((id) => map.getSource(id) && map.removeSource(id))
        map.getCanvas().style.cursor = ''
      } catch {
        /* map already disposed */
      }
    }
  }, [map, data, selectedId])

  // 4. Fit the view for new results only (not when the user selects another route).
  useEffect(() => {
    if (!map || !data) return
    const b = new maplibregl.LngLatBounds()
    data.routes.forEach((r) => r.geometry.coordinates.forEach((c) => b.extend(c as [number, number])))
    if (!b.isEmpty()) {
      map.fitBounds(b, { padding: { top: 70, right: 70, bottom: 130, left: 70 }, duration: 800 })
    }
  }, [map, data])

  // 5. Create the map once. `map` state is set once the style finishes parsing.
  useEffect(() => {
    const el = box.current
    if (!el) return
    let alive = true
    const m = new maplibregl.Map({ container: el, style: STYLE_URL, center: [0, 25], zoom: 1.5 })
    m.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right')
    const markReady = () => {
      if (alive) setMap(m)
    }
    if (m.isStyleLoaded()) {
      markReady()
    } else {
      m.once('style.load', markReady)
      m.once('load', markReady)
    }
    m.on('error', (e) => console.error('[map]', e.error ?? e))
    const ro = new ResizeObserver(() => m.resize())
    ro.observe(el)
    return () => {
      alive = false
      activePopupRef.current?.remove()
      activePopupRef.current = null
      ro.disconnect()
      m.remove()
    }
  }, [])

  return (
    <div className="relative h-full w-full">
      {/* The wrapper is absolutely positioned. MapLibre's CSS forces the inner div to
          position: relative, so the inner div gets an explicit size instead. */}
      <div className="absolute inset-0">
        <div ref={box} style={{ width: '100%', height: '100%' }} />
      </div>
      <Legend />
      <HeatmapControls
        heatmap={heatmap}
        loading={heatmapLoading}
        error={heatmapError}
        hour={heatmapHour}
        onHourChange={(h) => setPlayback({ target: heatmap, hour: h, playing: false })}
        visible={heatmapVisible}
        onToggleVisible={() => {
          setPlayback((prev) => ({ target: heatmap, hour: prev.target === heatmap ? prev.hour : 0, playing: false }))
          setHeatmapVisible((v) => !v)
        }}
        playing={playing}
        onTogglePlay={() =>
          setPlayback((prev) => ({
            target: heatmap,
            hour: prev.target === heatmap ? prev.hour : 0,
            playing: !(prev.target === heatmap && prev.playing),
          }))
        }
      />
    </div>
  )
}
