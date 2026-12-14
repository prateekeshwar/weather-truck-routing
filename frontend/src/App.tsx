import { useRef, useState } from 'react'
import { TriangleAlert, Truck } from 'lucide-react'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Skeleton } from '@/components/ui/skeleton'
import TripForm from '@/components/TripForm'
import RouteCards from '@/components/RouteCards'
import MapCanvas from '@/components/MapCanvas'
import { analyze, fetchHeatmap } from '@/api'
import type { AnalyzeRequest, AnalyzeResponse, HeatmapResponse } from '@/types'

export default function App() {
  const [data, setData] = useState<AnalyzeResponse | null>(null)
  const [heatmap, setHeatmap] = useState<HeatmapResponse | null>(null)
  const [heatmapLoading, setHeatmapLoading] = useState(false)
  const [heatmapError, setHeatmapError] = useState<string | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const requestSeq = useRef(0)

  async function run(req: AnalyzeRequest) {
    const seq = ++requestSeq.current
    setLoading(true)
    setError(null)
    setHeatmap(null)
    setHeatmapError(null)
    setHeatmapLoading(true)

    try {
      const d = await analyze(req)
      if (seq !== requestSeq.current) return
      setData(d)
      setSelectedId(d.recommended_route_id)
      setLoading(false)

      // Fetch corridor heatmap after analyze so directions/weather caches are already warm.
      try {
        const hm = await fetchHeatmap(req)
        if (seq !== requestSeq.current) return
        setHeatmap(hm)
      } catch (hmErr) {
        if (seq !== requestSeq.current) return
        setHeatmapError(hmErr instanceof Error ? hmErr.message : 'Unable to load corridor heatmap')
      } finally {
        if (seq === requestSeq.current) setHeatmapLoading(false)
      }
    } catch (e) {
      if (seq !== requestSeq.current) return
      setError(e instanceof Error ? e.message : 'Something went wrong')
      setLoading(false)
      setHeatmapLoading(false)
    }
  }

  return (
    <div className="flex h-dvh flex-col md:flex-row">
      <aside className="h-1/2 w-full overflow-y-auto border-b bg-background p-4 md:h-full md:w-[440px] md:shrink-0 md:border-b-0 md:border-r">
        <div className="mb-4 flex items-center gap-2">
          <Truck className="size-5" />
          <h1 className="text-lg font-semibold">Weather-Aware Truck Routing</h1>
        </div>

        <TripForm loading={loading} onSubmit={run} />

        <div className="mt-5 grid gap-3">
          {error && (
            <Alert variant="destructive">
              <TriangleAlert />
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          )}

          {loading && [0, 1, 2].map((i) => <Skeleton key={i} className="h-44 w-full rounded-xl" />)}

          {!loading && data && (
            <>
              {data.warnings.map((w) => (
                <Alert key={w} className="border-amber-300 bg-amber-50 text-amber-900">
                  <TriangleAlert />
                  <AlertDescription className="text-amber-900">{w}</AlertDescription>
                </Alert>
              ))}
              <RouteCards data={data} selectedId={selectedId} onSelect={setSelectedId} />
            </>
          )}

          {!loading && !data && !error && (
            <p className="text-sm text-muted-foreground">
              Enter a trip to compare three routes by weather risk at your truck's arrival time at each checkpoint.
            </p>
          )}
        </div>

        <footer className="mt-6 text-xs text-muted-foreground">
          Weather data by{' '}
          <a className="underline" href="https://open-meteo.com/" target="_blank" rel="noreferrer">
            Open-Meteo.com
          </a>
        </footer>
      </aside>

      <main className="min-h-0 flex-1">
        <MapCanvas
          data={data}
          heatmap={heatmap}
          heatmapLoading={heatmapLoading}
          heatmapError={heatmapError}
          selectedId={selectedId}
          onSelect={setSelectedId}
        />
      </main>
    </div>
  )
}