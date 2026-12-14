import { Badge } from '@/components/ui/badge'
import { Card, CardContent } from '@/components/ui/card'
import { cn } from '@/lib/utils'
import { RISK_COLORS, RISK_LABELS, ROUTE_COLORS, UNKNOWN_COLOR } from '@/constants'
import type { AnalyzeResponse, RouteResult } from '@/types'

const KEYS = ['low', 'moderate', 'high', 'severe', 'no_travel'] as const

function duration(s: number) {
  return `${Math.floor(s / 3600)}h ${Math.round((s % 3600) / 60)}m`
}

function RiskBar({ route }: { route: RouteResult }) {
  const s = route.summary
  const total = KEYS.reduce((a, k) => a + s.miles_by_risk[k], 0) + s.unknown_miles || 1
  return (
    <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-muted">
      {KEYS.map(
        (k, i) =>
          s.miles_by_risk[k] > 0 && (
            <div key={k} style={{ width: `${(s.miles_by_risk[k] / total) * 100}%`, background: RISK_COLORS[i] }} />
          ),
      )}
      {s.unknown_miles > 0 && <div style={{ width: `${(s.unknown_miles / total) * 100}%`, background: UNKNOWN_COLOR }} />}
    </div>
  )
}

interface Props {
  data: AnalyzeResponse
  selectedId: string | null
  onSelect: (id: string) => void
}

export default function RouteCards({ data, selectedId, onSelect }: Props) {
  return (
    <div className="grid gap-3">
      {data.routes.map((r) => {
        const s = r.summary
        const selected = r.id === selectedId
        return (
          <Card
            key={r.id}
            role="button"
            tabIndex={0}
            aria-pressed={selected}
            onClick={() => onSelect(r.id)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault()
                onSelect(r.id)
              }
            }}
            className={cn(
              'cursor-pointer gap-3 border-l-4 py-4 transition hover:shadow-md',
              selected && 'ring-2 ring-foreground',
            )}
            style={{ borderLeftColor: ROUTE_COLORS[r.id] }}
          >
            <CardContent className="grid gap-3 px-4">
              <div className="flex items-center gap-2">
                <span className="font-semibold">{r.name}</span>
                <Badge variant="secondary">#{r.rank}</Badge>
                {r.recommended && <Badge className="bg-emerald-600 text-white hover:bg-emerald-600">Recommended</Badge>}
              </div>

              <div className="text-sm text-muted-foreground">
                {s.distance_mi.toFixed(0)} mi · {duration(s.duration_s)} · arrives{' '}
                {new Date(s.arrival_time).toLocaleString([], { weekday: 'short', hour: 'numeric', minute: '2-digit' })}
              </div>

              <RiskBar route={r} />

              <div className="grid grid-cols-5 gap-1 text-center">
                {KEYS.map((k, i) => (
                  <div key={k} className="rounded-md bg-muted/60 px-1 py-1.5">
                    <div className="text-sm font-semibold tabular-nums">{s.miles_by_risk[k].toFixed(0)}</div>
                    <div className="flex items-center justify-center gap-1 text-[10px] text-muted-foreground">
                      <span className="size-1.5 rounded-full" style={{ background: RISK_COLORS[i] }} />
                      {RISK_LABELS[i]}
                    </div>
                  </div>
                ))}
              </div>

              <div className="text-xs text-muted-foreground">
                Miles by risk level · average risk {s.avg_risk.toFixed(2)} / 4
                {s.unknown_miles > 0.5 && ` · ${s.unknown_miles.toFixed(0)} mi no forecast`}
              </div>

              {r.recommended && data.reasons.length > 0 && (
                <div className="rounded-md bg-emerald-50 p-2.5 text-xs text-emerald-900">
                  <div className="mb-1 font-semibold">Why recommended</div>
                  <ul className="list-disc space-y-0.5 pl-4">
                    {data.reasons.map((x) => (
                      <li key={x}>{x}</li>
                    ))}
                  </ul>
                </div>
              )}
            </CardContent>
          </Card>
        )
      })}
    </div>
  )
}