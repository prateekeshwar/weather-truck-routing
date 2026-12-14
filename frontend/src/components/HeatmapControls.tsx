import { Eye, EyeOff, LoaderCircle, Pause, Play } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Slider } from '@/components/ui/slider'
import { RISK_COLORS, RISK_LABELS, UNKNOWN_COLOR } from '@/constants'
import type { HeatmapResponse } from '@/types'

interface Props {
  heatmap: HeatmapResponse | null
  loading: boolean
  error: string | null
  hour: number
  onHourChange: (hour: number) => void
  visible: boolean
  onToggleVisible: () => void
  playing: boolean
  onTogglePlay: () => void
}

function frameSummary(heatmap: HeatmapResponse, hour: number) {
  const key = String(hour)
  let maxRisk = -1
  let elevatedCount = 0
  let maxWind = 0
  let maxPrecip = 0
  heatmap.geojson.features.forEach((f, idx) => {
    const level = f.properties[key]
    if (typeof level === 'number' && level >= 0) {
      if (level > maxRisk) maxRisk = level
      if (level >= 1) elevatedCount++
    }
    const t = heatmap.telemetry?.[idx]?.[hour]
    if (t) {
      if (t[1] > maxWind) maxWind = t[1]
      const precip = t[2] + t[3]
      if (precip > maxPrecip) maxPrecip = precip
    }
  })
  const time = new Date(new Date(heatmap.start).getTime() + hour * 3_600_000)
  return { maxRisk, elevatedCount, maxWind, maxPrecip, time }
}

export default function HeatmapControls({
  heatmap,
  loading,
  error,
  hour,
  onHourChange,
  visible,
  onToggleVisible,
  playing,
  onTogglePlay,
}: Props) {
  if (loading && !heatmap) {
    return (
      <div className="absolute bottom-6 left-3 z-10 flex items-center gap-2 rounded-lg border bg-background/95 px-3 py-2 text-xs shadow-md backdrop-blur">
        <LoaderCircle className="size-3.5 animate-spin text-muted-foreground" />
        <span>Loading 48h weather corridor heatmap…</span>
      </div>
    )
  }

  if (error && !heatmap) {
    return (
      <div className="absolute bottom-6 left-3 z-10 rounded-lg border border-amber-300 bg-amber-50/95 px-3 py-2 text-xs text-amber-900 shadow-md">
        Corridor heatmap unavailable: {error}
      </div>
    )
  }

  if (!heatmap) return null

  const maxHour = Math.max(0, heatmap.hours - 1)
  const { maxRisk, elevatedCount, maxWind, maxPrecip, time } = frameSummary(heatmap, hour)
  const peakColor = maxRisk >= 0 ? RISK_COLORS[maxRisk] : UNKNOWN_COLOR
  const peakLabel = maxRisk >= 0 ? RISK_LABELS[maxRisk] : 'No forecast'

  return (
    <div className="absolute bottom-6 left-3 right-3 z-10 rounded-xl border bg-background/95 p-3 text-xs shadow-lg backdrop-blur md:right-auto md:w-[440px]">
      <div className="mb-2 flex items-center justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="font-semibold">Weather Heatmap</span>
            <span
              className="inline-flex items-center rounded px-1.5 py-0.5 text-[10px] font-semibold text-white"
              style={{ background: peakColor }}
            >
              Peak: {peakLabel}
            </span>
            <span className="text-[11px] tabular-nums text-muted-foreground">
              Max wind {maxWind.toFixed(1)} mph
              {maxPrecip > 0 ? ` · ${maxPrecip.toFixed(2)} in/hr` : ''}
            </span>
            {elevatedCount > 0 && (
              <span className="text-[11px] text-amber-700 font-medium">
                · {elevatedCount} Mod+
              </span>
            )}
          </div>
          <div className="mt-0.5 truncate text-[11px] text-muted-foreground">
            +{hour}h ·{' '}
            {time.toLocaleString([], {
              weekday: 'short',
              month: 'short',
              day: 'numeric',
              hour: 'numeric',
              minute: '2-digit',
            })}
          </div>
        </div>

        <Button
          type="button"
          variant="outline"
          size="icon-sm"
          onClick={onToggleVisible}
          title={visible ? 'Hide weather heatmap' : 'Show weather heatmap'}
          aria-label={visible ? 'Hide weather heatmap' : 'Show weather heatmap'}
        >
          {visible ? <Eye className="size-3.5" /> : <EyeOff className="size-3.5" />}
        </Button>
      </div>

      <div className="flex items-center gap-2.5">
        <Button
          type="button"
          variant="secondary"
          size="icon-sm"
          onClick={onTogglePlay}
          disabled={!visible}
          title={playing ? 'Pause forecast playback' : 'Play 0–48h forecast'}
          aria-label={playing ? 'Pause forecast playback' : 'Play 0–48h forecast'}
        >
          {playing ? <Pause className="size-3.5" /> : <Play className="size-3.5" />}
        </Button>

        <div className="flex-1">
          <Slider
            min={0}
            max={maxHour}
            step={1}
            value={[hour]}
            disabled={!visible}
            aria-label="Forecast hour offset (0 to 48 hours)"
            onValueChange={(v) => {
              const next = Array.isArray(v) ? v[0] : v
              if (typeof next === 'number') onHourChange(next)
            }}
          />
          <div className="mt-1 flex justify-between text-[10px] text-muted-foreground">
            <span>0h (Departure)</span>
            <span>+24h</span>
            <span>+48h</span>
          </div>
        </div>
      </div>
    </div>
  )
}
