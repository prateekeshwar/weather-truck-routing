import { useId, useState, type FormEvent } from 'react'
import { LoaderCircle } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import PlaceInput from '@/components/PlaceInput'
import type { AnalyzeRequest, PlaceValue } from '@/types'

const pad = (n: number) => String(n).padStart(2, '0')
// <input type="datetime-local"> wants local time as YYYY-MM-DDTHH:mm
const toLocalInput = (d: Date) =>
  `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`

const MAX_DAYS = 14 // matches the backend forecast limit

interface Props {
  loading: boolean
  onSubmit: (req: AnalyzeRequest) => void
}

export default function TripForm({ loading, onSubmit }: Props) {
  const ids = { dep: useId(), load: useId(), interval: useId() }
  const [origin, setOrigin] = useState<PlaceValue>({ label: '' })
  const [destination, setDestination] = useState<PlaceValue>({ label: '' })
  const [departure, setDeparture] = useState(() => {
    const d = new Date(Date.now() + 60 * 60 * 1000)
    d.setMinutes(0, 0, 0)
    return toLocalInput(d)
  })
  const [load, setLoad] = useState('45000')
  const [interval, setIntervalMiles] = useState<10 | 25 | 50>(25)
  const [formError, setFormError] = useState<string | null>(null)

const [bounds] = useState(() => {
    const now = Date.now()
    return { min: toLocalInput(new Date(now)), max: toLocalInput(new Date(now + MAX_DAYS * 86_400_000)) }
  })

  function submit(e: FormEvent) {
    e.preventDefault()
    const lb = Number(load)
    const when = new Date(departure) // parsed as the browser's local time
    if (!origin.label.trim() || !destination.label.trim()) return setFormError('Enter both an origin and a destination.')
    if (Number.isNaN(when.getTime())) return setFormError('Choose a departure date and time.')
    if (!Number.isFinite(lb) || lb < 0 || lb > 200_000) return setFormError('Load weight must be between 0 and 200,000 lb.')
    setFormError(null)
    onSubmit({
      origin,
      destination,
      departure_time: when.toISOString(), // sent as UTC; the server works in UTC
      load_weight_lb: lb,
      interval_miles: interval,
    })
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <p className="rounded-md bg-muted px-3 py-2 text-xs text-muted-foreground">
        Enter any origin and destination worldwide. Pick a suggestion for the most accurate route.
      </p>
      <PlaceInput label="Origin" value={origin} onChange={setOrigin} placeholder="e.g. Dallas, TX" />
      <PlaceInput label="Destination" value={destination} onChange={setDestination} placeholder="e.g. Denver, CO" />

      <div className="grid gap-1.5">
        <Label htmlFor={ids.dep}>Departure (your local time)</Label>
        <Input
          id={ids.dep}
          type="datetime-local"
          value={departure}
          min={bounds.min}
          max={bounds.max}
          required
          onChange={(e) => setDeparture(e.target.value)}
        />
      </div>

      <div className="grid grid-cols-2 gap-3">
        <div className="grid gap-1.5">
          <Label htmlFor={ids.load}>Load weight (lb)</Label>
          <Input
            id={ids.load}
            type="number"
            inputMode="numeric"
            min={0}
            max={200000}
            step={500}
            value={load}
            required
            onChange={(e) => setLoad(e.target.value)}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={ids.interval}>Checkpoint every</Label>
          <Select value={String(interval)} onValueChange={(v) => setIntervalMiles(Number(v) as 10 | 25 | 50)}>
            <SelectTrigger id={ids.interval} className="w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {[10, 25, 50].map((n) => (
                <SelectItem key={n} value={String(n)}>
                  {n} miles
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>

      {formError && <p className="text-sm text-destructive">{formError}</p>}

      <Button type="submit" disabled={loading}>
        {loading && <LoaderCircle className="animate-spin" />}
        {loading ? 'Analyzing weather along 3 routes…' : 'Find safest route'}
      </Button>
    </form>
  )
}