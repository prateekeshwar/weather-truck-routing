import { useEffect, useId, useState } from 'react'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import type { PlaceValue } from '@/types'

interface Props {
  label: string
  value: PlaceValue
  onChange: (v: PlaceValue) => void
  placeholder?: string
}

export default function PlaceInput({ label, value, onChange, placeholder }: Props) {
  const id = useId()
  const [found, setFound] = useState<{ q: string; items: Required<PlaceValue>[] }>({ q: '', items: [] })
  const [open, setOpen] = useState(false)

  const q = value.label.trim()
  // Coordinates present means a suggestion was picked, so no need to search again.
  const searchable = value.lat === undefined && q.length >= 3

  useEffect(() => {
    if (!searchable) return
    let cancelled = false
    const t = setTimeout(async () => {
      try {
        const r = await fetch(`/api/geocode/?q=${encodeURIComponent(q)}`)
        if (!r.ok) return
        const d = await r.json()
        if (!cancelled) setFound({ q, items: d.results ?? [] })
      } catch {
        /* suggestions are optional */
      }
    }, 300)
    return () => {
      cancelled = true
      clearTimeout(t)
    }
  }, [q, searchable])

  const items = searchable && found.q === q ? found.items : []

  return (
    <div className="grid gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      <div className="relative">
        <Input
          id={id}
          value={value.label}
          placeholder={placeholder}
          autoComplete="off"
          required
          onChange={(e) => {
            onChange({ label: e.target.value }) // typing clears any picked coordinates
            setOpen(true)
          }}
          onFocus={() => setOpen(true)}
          onBlur={() => setTimeout(() => setOpen(false), 150)}
        />
        {open && items.length > 0 && (
          <ul className="absolute z-20 mt-1 max-h-56 w-full overflow-y-auto rounded-md border bg-popover text-sm shadow-md">
            {items.map((p) => (
              <li
                key={`${p.lon},${p.lat}`}
                className="cursor-pointer px-3 py-2 hover:bg-accent"
        onMouseDown={() => {
                  onChange({ label: p.label, lat: p.lat, lon: p.lon })
                  setOpen(false)
                }}
              >
                {p.label}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}