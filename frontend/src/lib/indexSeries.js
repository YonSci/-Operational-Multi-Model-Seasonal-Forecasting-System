// Sentinel-2 vegetation index time series of a site or farm (tracker/data/s2/, scripts/s2_index_series.py): the views
// of a season or month of one year by view, dekad or month, against the same steps of the other years, and the
// anomaly of the season (or of the part of it seen so far).

export const PERIODS = [
  { id: 'OND', label: 'Oct-Dec (OND, short rains)', months: [10, 11, 12] },
  { id: 'MAM', label: 'Mar-May (MAM, long rains)', months: [3, 4, 5] },
  { id: 'JJAS', label: 'Jun-Sep (JJAS)', months: [6, 7, 8, 9] },
  { id: 'JF', label: 'Jan-Feb (JF)', months: [1, 2] },
  ...['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
    .map((n, i) => ({ id: `M${i + 1}`, label: n, months: [i + 1] })),
]
export const STEPS = [
  { id: 'view', label: 'Each clear view' },
  { id: 'dekad', label: 'Dekad (10 days)' },
  { id: 'month', label: 'Month' },
]
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const DAY = 86400000
const SD_FLOOR = 0.02          // index units: the spread of the other years is at least this (a few similar years are not 0)
const MIN_YEARS = 3            // other years with a value for a band, a z-score or a rank

export const periodOf = id => PERIODS.find(p => p.id === id) ?? PERIODS[0]
export const fmtDay = iso => { const [, m, d] = iso.split('-').map(Number); return `${d} ${MON[m - 1]}` }

// "date,clear,ndvi,..." -> [{date, y, m, d, clear, ndvi, ...}] (empty cells -> null)
export function parseSeries(text) {
  const lines = String(text ?? '').trim().split(/\r?\n/)
  if (lines.length < 2) return []
  const head = lines[0].split(',')
  return lines.slice(1).map(l => {
    const v = l.split(','), r = {}
    head.forEach((h, i) => { r[h] = h === 'date' ? v[i] : (v[i] === '' || v[i] == null ? null : Number(v[i])) })
    const [y, m, d] = r.date.split('-').map(Number)
    return { ...r, y, m, d }
  }).filter(r => r.y)
}

const startOf = (p, year) => Date.UTC(year, p.months[0] - 1, 1)
const endOf = (p, year) => Date.UTC(year, p.months[p.months.length - 1], 1) - DAY      // last day
export const periodDays = (p, year) => Math.round((endOf(p, year) - startOf(p, year)) / DAY) + 1
const inPeriod = (r, p) => p.months.includes(r.m)
const dekadOf = d => (d <= 10 ? 1 : d <= 20 ? 2 : 3)
const stepKey = (r, step) => (step === 'month' ? `${r.m}` : step === 'dekad' ? `${r.m}-${dekadOf(r.d)}` : r.date)
// the day of a step's middle, counted from the period's first day (0)
function stepX(key, step, p, year) {
  const s = startOf(p, year)
  if (step === 'month') { const m = Number(key); return (Date.UTC(year, m - 1, 15) - s) / DAY }
  if (step === 'dekad') {
    const [m, k] = key.split('-').map(Number)
    const last = new Date(Date.UTC(year, m, 0)).getUTCDate()
    const mid = k === 1 ? 5.5 : k === 2 ? 15.5 : (21 + last) / 2
    return (Date.UTC(year, m - 1, 1) - s) / DAY + mid - 1
  }
  const [y, m, d] = key.split('-').map(Number)
  return (Date.UTC(y, m - 1, d) - s) / DAY
}
function stepLabel(key, step) {
  if (step === 'month') return MON[Number(key) - 1]
  if (step === 'dekad') { const [m, k] = key.split('-').map(Number); return `${MON[m - 1]} dekad ${k}` }
  return fmtDay(key)
}
const mean = a => (a.length ? a.reduce((t, v) => t + v, 0) / a.length : null)
const sd = a => { if (a.length < 2) return null; const m = mean(a); return Math.sqrt(a.reduce((t, v) => t + (v - m) ** 2, 0) / (a.length - 1)) }
const quant = (a, q) => { if (!a.length) return null; const s = [...a].sort((x, y) => x - y), i = (s.length - 1) * q, lo = Math.floor(i); return s[lo] + (s[Math.min(lo + 1, s.length - 1)] - s[lo]) * (i - lo) }

// {year: {stepKey: mean}} of one index over a period, by dekad or month
function byYear(rows, p, step, key) {
  const out = {}
  for (const r of rows) {
    if (!inPeriod(r, p) || r[key] == null) continue
    const k = stepKey(r, step);
    ((out[r.y] ??= {})[k] ??= []).push(r[key])
  }
  for (const y in out) for (const k in out[y]) out[y][k] = mean(out[y][k])
  return out
}

// The years with views in the period, and which of them are complete (the period ended before the newest view)
export function yearsOf(rows, periodId) {
  const p = periodOf(periodId)
  const last = rows.length ? rows[rows.length - 1].date : null
  const ys = [...new Set(rows.filter(r => inPeriod(r, p)).map(r => r.y))].sort()
  const iso = t => new Date(t).toISOString().slice(0, 10)
  return ys.map(y => ({ year: y, complete: last != null && iso(endOf(p, y)) <= last }))
}

// The chart of one index: this year's points and the other years' mean and 10-90% band (by dekad when step is
// 'view'), and the anomaly of each point
export function seriesFor(rows, { periodId, year, step, key }) {
  const p = periodOf(periodId)
  const bstep = step === 'view' ? 'dekad' : step
  const all = byYear(rows, p, bstep, key)
  const others = Object.keys(all).map(Number).filter(y => y !== year)
  const base = {}
  for (const y of others) for (const [k, v] of Object.entries(all[y])) (base[k] ??= []).push(v)
  const bstat = k => {
    const a = base[k] ?? []
    return a.length ? { mean: mean(a), lo: a.length >= MIN_YEARS ? quant(a, 0.1) : null, hi: a.length >= MIN_YEARS ? quant(a, 0.9) : null,
                        sd: sd(a), n: a.length } : null
  }
  const pts = []
  if (step === 'view') {
    for (const r of rows) {
      if (r.y !== year || !inPeriod(r, p) || r[key] == null) continue
      const b = bstat(stepKey(r, 'dekad'))
      pts.push({ x: stepX(r.date, 'view', p, year), label: fmtDay(r.date), date: r.date, value: r[key], clear: r.clear, ...anomaly(r[key], b) })
    }
  } else {
    const mine = all[year] ?? {}
    for (const k of Object.keys(mine)) {
      const b = bstat(k)
      pts.push({ x: stepX(k, step, p, year), label: stepLabel(k, step), key: k, value: mine[k], ...anomaly(mine[k], b) })
    }
  }
  // the other years' line and band at every dekad or month of the period
  const band = []
  for (const m of p.months) {
    for (const k of bstep === 'month' ? [`${m}`] : [`${m}-1`, `${m}-2`, `${m}-3`]) {
      const b = bstat(k)
      if (b) band.push({ x: stepX(k, bstep, p, year), label: stepLabel(k, bstep), base: b.mean, band: b.lo != null ? [b.lo, b.hi] : null, years: b.n })
    }
  }
  pts.sort((a, b) => a.x - b.x)
  return { points: pts, band, years: others.length, days: periodDays(p, year), start: startOf(p, year) }
}

function anomaly(v, b) {
  if (!b || v == null) return { base: null, anom: null, z: null, years: b?.n ?? 0 }
  const z = b.n >= MIN_YEARS ? (v - b.mean) / Math.max(b.sd ?? 0, SD_FLOOR) : null
  return { base: b.mean, anom: v - b.mean, z, years: b.n }
}

// The period's anomaly for every index: this year's mean of its dekads with a view against the same dekads of each
// other year (so a season in progress is compared with the same part of the other seasons)
export function seasonAnomaly(rows, { periodId, year, keys }) {
  const p = periodOf(periodId)
  const mineRows = rows.filter(r => r.y === year && inPeriod(r, p))
  const through = mineRows.length ? mineRows[mineRows.length - 1].date : null
  const out = {}
  for (const key of keys) {
    const all = byYear(rows, p, 'dekad', key)
    const mine = all[year] ?? {}
    const dk = Object.keys(mine)
    if (!dk.length) { out[key] = null; continue }
    const now = mean(dk.map(k => mine[k]))
    const others = []
    for (const y of Object.keys(all).map(Number).filter(y => y !== year)) {
      const got = dk.filter(k => all[y][k] != null)
      if (got.length >= Math.ceil(dk.length / 2)) others.push({ year: y, mean: mean(got.map(k => all[y][k])) })
    }
    const vals = others.map(o => o.mean)
    const bm = mean(vals), bs = sd(vals)
    out[key] = { now, dekads: dk.length, base: bm, sd: bs, years: others.length, perYear: others,
                 anom: bm == null ? null : now - bm,
                 z: vals.length >= MIN_YEARS ? (now - bm) / Math.max(bs ?? 0, SD_FLOOR) : null,
                 lower: vals.filter(v => v < now).length }
  }
  return { through, views: mineRows.length, indices: out }
}

// -- Which series belongs to a farm or a site ----------------------------------------------------------------------
const km = (la1, lo1, la2, lo2) => {
  const r = Math.PI / 180, x = (lo2 - lo1) * r * Math.cos((la1 + la2) / 2 * r), y = (la2 - la1) * r
  return 6371 * Math.sqrt(x * x + y * y)
}
function inRing(x, y, ring) {
  let inside = false
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i], [xj, yj] = ring[j]
    if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) inside = !inside
  }
  return inside
}
const polys = g => (g?.type === 'Polygon' ? [g.coordinates] : g?.type === 'MultiPolygon' ? g.coordinates : [])

// place: {lat, lon, geometry?, ha?}. A farm gets a series of its own outline (same box, similar area), else a site
// inside it or within 1 km; a site gets its own (within 1 km). -> {entry, how: 'own' | 'site'} or null
export function matchPlace(index, place) {
  const list = index?.places ?? []
  if (place?.geometry) {
    const [lon, lat] = [place.lon, place.lat]
    const own = list.find(e => e.shape === 'boundary' && place.ha && e.area_ha / place.ha > 0.67 && e.area_ha / place.ha < 1.5
                               && lon >= e.bbox[0] && lon <= e.bbox[2] && lat >= e.bbox[1] && lat <= e.bbox[3])
    if (own) return { entry: own, how: 'own' }
    const site = list.find(e => e.kind === 'site' && (polys(place.geometry).some(p => inRing(e.lon, e.lat, p[0])) || km(e.lat, e.lon, lat, lon) <= 1))
    return site ? { entry: site, how: 'site' } : null
  }
  if (place?.lat == null) return null
  const near = list.filter(e => e.kind === 'site').map(e => ({ e, d: km(e.lat, e.lon, place.lat, place.lon) })).sort((a, b) => a.d - b.d)[0]
  return near && near.d <= 1 ? { entry: near.e, how: 'own' } : null
}
