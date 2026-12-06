// Vegetation index time series of a farm or a monitoring site (Sentinel-2, computed nightly on Earth Engine by
// scripts/s2_index_series.py -> tracker/data/s2/): a season or month of one year by view, dekad or month against the
// other years since 2019, and the anomaly of the twelve indices over that season (or the part of it seen so far).
import { useEffect, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Bar, BarChart, CartesianGrid, Cell, ComposedChart, Area, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { INDICES } from '../lib/s2indices'
import { PERIODS, STEPS, fmtDay, matchPlace, parseSeries, periodOf, seasonAnomaly, seriesFor, yearsOf } from '../lib/indexSeries'

const DATA = 'tracker/data/s2/'
const getText = path => fetch(path).then(r => (r.ok ? r.text() : null))
const f2 = v => (v == null || Number.isNaN(v) ? 'n/a' : v.toFixed(2))
const sgn = v => (v == null ? 'n/a' : `${v >= 0 ? '+' : ''}${v.toFixed(2)}`)
const lbl = { fontSize: 12, color: 'var(--text-meta)' }
const sel = { background: 'var(--bg-elevated)', color: 'var(--text-primary)', border: '1px solid var(--border-primary)', borderRadius: 6,
              padding: '3px 6px', fontSize: 12.5, minHeight: 28 }
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

// the season in progress, or the last one (OND from October to February, MAM from March to September)
function defaultPeriod(lastIso) {
  const [y, m] = (lastIso ?? new Date().toISOString()).slice(0, 7).split('-').map(Number)
  if (m >= 10) return { periodId: 'OND', year: y }
  if (m <= 2) return { periodId: 'OND', year: y - 1 }
  return { periodId: 'MAM', year: y }
}
const zWord = z => (z == null ? '' : z <= -1.5 ? 'much less green than usual' : z <= -0.75 ? 'less green than usual'
  : z < 0.75 ? 'near usual' : z < 1.5 ? 'greener than usual' : 'much greener than usual')

function downloadCSV(name, rows) {
  const url = URL.createObjectURL(new Blob([rows.join('\n') + '\n'], { type: 'text/csv' }))
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.appendChild(a); a.click(); a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 2000)
}

export default function IndexSeries({ place }) {
  const idx = useQuery({ queryKey: ['s2-index'], staleTime: 30 * 60_000, queryFn: async () => { const t = await getText(DATA + 'index.json'); try { return t ? JSON.parse(t) : null } catch { return null } } })
  const match = useMemo(() => matchPlace(idx.data, place), [idx.data, place])
  const file = match?.entry?.file
  const csv = useQuery({ queryKey: ['s2-series', file, match?.entry?.last], enabled: !!file, staleTime: 30 * 60_000,
                         queryFn: async () => parseSeries(await getText(DATA + file)) })
  const rows = csv.data ?? []
  const last = rows.length ? rows[rows.length - 1].date : null
  const [periodId, setPeriodId] = useState(null)
  const [year, setYear] = useState(null)
  const [step, setStep] = useState('dekad')
  const [key, setKey] = useState('ndvi')
  useEffect(() => { if (last && periodId == null) { const d = defaultPeriod(last); setPeriodId(d.periodId); setYear(d.year) } }, [last, periodId])
  const years = useMemo(() => (periodId ? yearsOf(rows, periodId) : []), [rows, periodId])
  useEffect(() => { if (years.length && year != null && !years.some(y => y.year === year)) setYear(years[years.length - 1].year) }, [years, year])

  const ser = useMemo(() => (periodId && year ? seriesFor(rows, { periodId, year, step, key }) : null), [rows, periodId, year, step, key])
  const ano = useMemo(() => (periodId && year ? seasonAnomaly(rows, { periodId, year, keys: INDICES.map(i => i.key) }) : null), [rows, periodId, year])
  const ix = INDICES.find(i => i.key === key) ?? INDICES[0]
  const p = periodId ? periodOf(periodId) : null
  const inProgress = years.find(y => y.year === year)?.complete === false

  if (idx.isLoading) return null
  if (!match) {
    return (
      <section aria-label="Vegetation index time series" style={{ border: '1px solid var(--border-primary)', borderRadius: 10, padding: '10px 12px' }}>
        <div style={{ fontWeight: 700, color: 'var(--heading)', fontSize: 14 }}>Vegetation index time series</div>
        <p style={{ margin: '4px 0 0', fontSize: 13, lineHeight: 1.5 }}>
          Not available here yet. The series are computed every night for the monitoring sites and for farm boundaries registered
          with the platform; ask the platform team to add this farm&apos;s boundary file (GeoJSON or KML).
        </p>
      </section>
    )
  }
  const e = match.entry
  const chart = ser && [...ser.band.map(b => ({ x: b.x, base: b.base, band: b.band })), ...ser.points.map(q => ({ x: q.x, value: q.value, label: q.label }))]
    .sort((a, b) => a.x - b.x)
  // ticks at the first day of each month of the period
  const ticks = p && year ? p.months.map(m => (Date.UTC(year, m - 1, 1) - Date.UTC(year, p.months[0] - 1, 1)) / 86400000) : []
  const tickLabel = x => { const d = new Date(ser.start + x * 86400000); return `${d.getUTCDate()} ${MON[d.getUTCMonth()]}` }
  const save = () => {
    const q = t => `"${String(t).replace(/"/g, '""')}"`
    const out = ['place,period,year,step,index,label,value,other_years_mean,anomaly,z,other_years']
    for (const i of INDICES) {
      const s = seriesFor(rows, { periodId, year, step, key: i.key })
      for (const pt of s.points) out.push([q(e.name), periodId, year, step, i.name, q(pt.label), f2(pt.value), f2(pt.base), pt.anom == null ? '' : pt.anom.toFixed(3), pt.z == null ? '' : pt.z.toFixed(2), pt.years].join(','))
    }
    downloadCSV(`${e.id}_${periodId}_${year}_${step}.csv`, out)
  }
  return (
    <section aria-label="Vegetation index time series" style={{ border: '1px solid var(--border-primary)', borderRadius: 10, padding: '10px 12px', display: 'flex', flexDirection: 'column', gap: 8 }}>
      <div>
        <div style={{ fontWeight: 700, color: 'var(--heading)', fontSize: 14 }}>Vegetation index time series (Sentinel-2)</div>
        <div style={lbl}>
          {match.how === 'own' ? (e.shape === 'boundary' ? `${e.name}: its boundary (${Math.round(e.area_ha).toLocaleString()} ha)` : `${e.name}: ${e.shape} around the site`)
            : `From the monitoring site ${e.name} (${e.shape === 'boundary' ? 'its boundary' : e.shape + ' around it'}), not this farm's own outline`}
          {`; ${e.views} clear views ${fmtDay(e.first)} ${e.first.slice(0, 4)} to ${fmtDay(e.last)} ${e.last.slice(0, 4)}`}
        </div>
      </div>
      {csv.isLoading && <p role="status" style={{ margin: 0, fontSize: 13 }}>Loading the series...</p>}
      {rows.length > 0 && periodId && (
        <>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, alignItems: 'center' }}>
            <label style={lbl}>Season or month{' '}
              <select style={sel} value={periodId} onChange={ev => setPeriodId(ev.target.value)}>
                <optgroup label="Seasons">{PERIODS.filter(q => q.months.length > 1).map(q => <option key={q.id} value={q.id}>{q.label}</option>)}</optgroup>
                <optgroup label="Months">{PERIODS.filter(q => q.months.length === 1).map(q => <option key={q.id} value={q.id}>{q.label}</option>)}</optgroup>
              </select>
            </label>
            <label style={lbl}>Year{' '}
              <select style={sel} value={year ?? ''} onChange={ev => setYear(Number(ev.target.value))}>
                {years.map(y => <option key={y.year} value={y.year}>{y.year}{y.complete ? '' : ' (so far)'}</option>)}
              </select>
            </label>
            <label style={lbl}>Time step{' '}
              <select style={sel} value={step} onChange={ev => setStep(ev.target.value)}>
                {STEPS.map(s => <option key={s.id} value={s.id}>{s.label}</option>)}
              </select>
            </label>
            <label style={lbl}>Index{' '}
              <select style={sel} value={key} onChange={ev => setKey(ev.target.value)}>
                {INDICES.map(i => <option key={i.key} value={i.key}>{i.name}</option>)}
              </select>
            </label>
          </div>
          {ser && ser.points.length === 0 && (
            <p style={{ margin: 0, fontSize: 13 }}>No clear view in {p.label} {year}: clouds covered the place every time.</p>
          )}
          {ser && ser.points.length > 0 && (
            <>
              <div style={{ fontSize: 12.5, color: 'var(--text-body)' }}>
                <strong>{ix.name}</strong> ({ix.purpose.toLowerCase()}), {p.label} {year}{inProgress ? ' so far' : ''}:
                line and dots this year, dashed the mean of the other {ser.years} years, shaded the range of 8 in 10 of them.
              </div>
              <div style={{ width: '100%', height: 220 }}>
                <ResponsiveContainer>
                  <ComposedChart data={chart} margin={{ top: 6, right: 8, bottom: 4, left: -12 }}>
                    <CartesianGrid stroke="var(--chart-grid)" strokeDasharray="3 3"/>
                    <XAxis type="number" dataKey="x" domain={[0, ser.days - 1]} ticks={ticks} tickFormatter={tickLabel}
                           tick={{ fontSize: 11, fill: 'var(--chart-axis)' }} stroke="var(--chart-axis)"/>
                    <YAxis tick={{ fontSize: 11, fill: 'var(--chart-axis)' }} stroke="var(--chart-axis)" domain={['auto', 'auto']}
                           tickFormatter={v => v.toFixed(2)}/>
                    <Tooltip contentStyle={{ background: 'var(--chart-tooltip-bg)', border: '1px solid var(--border-primary)', fontSize: 12 }}
                             labelFormatter={x => tickLabel(x)}
                             formatter={(v, n) => [Array.isArray(v) ? `${f2(v[0])} to ${f2(v[1])}` : f2(v),
                                                   n === 'value' ? `${year}` : n === 'base' ? 'Other years, mean' : 'Other years, 8 in 10']}/>
                    <Area dataKey="band" stroke="none" fill="var(--text-muted)" fillOpacity={0.18} connectNulls isAnimationActive={false}/>
                    <Line dataKey="base" stroke="var(--text-muted)" strokeDasharray="5 4" dot={false} connectNulls isAnimationActive={false}/>
                    <Line dataKey="value" stroke="var(--accent-blue)" strokeWidth={2} dot={{ r: 3, fill: 'var(--accent-blue)' }} connectNulls isAnimationActive={false}/>
                  </ComposedChart>
                </ResponsiveContainer>
              </div>
              <div style={{ fontSize: 12.5, color: 'var(--text-body)' }}>Anomaly: this year minus the other years&apos; mean at the same {step === 'month' ? 'month' : 'dekad'}</div>
              <div style={{ width: '100%', height: 120 }}>
                <ResponsiveContainer>
                  <BarChart data={ser.points} margin={{ top: 4, right: 8, bottom: 4, left: -12 }}>
                    <CartesianGrid stroke="var(--chart-grid)" strokeDasharray="3 3"/>
                    <XAxis type="number" dataKey="x" domain={[0, ser.days - 1]} ticks={ticks} tickFormatter={tickLabel}
                           tick={{ fontSize: 11, fill: 'var(--chart-axis)' }} stroke="var(--chart-axis)"/>
                    <YAxis tick={{ fontSize: 11, fill: 'var(--chart-axis)' }} stroke="var(--chart-axis)" tickFormatter={v => v.toFixed(2)}
                           domain={[lo => Math.min(0, lo), hi => Math.max(0, hi)]}/>
                    <ReferenceLine y={0} stroke="var(--chart-axis)"/>
                    <Tooltip contentStyle={{ background: 'var(--chart-tooltip-bg)', border: '1px solid var(--border-primary)', fontSize: 12 }}
                             labelFormatter={x => tickLabel(x)} formatter={v => [sgn(v), `${ix.name} anomaly`]}/>
                    <Bar dataKey="anom" barSize={step === 'month' ? 28 : step === 'dekad' ? 12 : 5} isAnimationActive={false}>
                      {ser.points.map((q, i) => <Cell key={i} fill={q.anom == null ? 'var(--text-muted)' : q.anom >= 0 ? 'var(--ok-text)' : 'var(--warn-text)'}/>)}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </>
          )}
          {ano && ano.views > 0 && (
            <>
              <div style={{ fontWeight: 700, color: 'var(--heading)', fontSize: 13, marginTop: 2 }}>
                {p.label} {year} anomaly{inProgress && ano.through ? ` so far (views to ${fmtDay(ano.through)})` : ''}
              </div>
              <div style={{ overflowX: 'auto' }}>
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12.5 }}>
                  <thead>
                    <tr>{['Index', `${year}`, 'Other years', 'Anomaly', 'z', 'Greener than'].map((h, i) => (
                      <th key={h} style={{ textAlign: i ? 'right' : 'left', fontWeight: 600, color: 'var(--text-meta)', padding: '3px 4px', fontSize: 11.5, borderBottom: '1px solid var(--border-primary)' }}>{h}</th>
                    ))}</tr>
                  </thead>
                  <tbody>
                    {INDICES.map(i => {
                      const a = ano.indices[i.key]
                      const td = { padding: '3px 4px', borderBottom: '1px solid var(--border-primary)', textAlign: 'right' }
                      return (
                        <tr key={i.key} style={{ background: i.key === key ? 'var(--bg-elevated)' : 'transparent', cursor: 'pointer' }} onClick={() => setKey(i.key)}>
                          <td style={{ ...td, textAlign: 'left', fontWeight: 700, color: 'var(--heading)' }}>{i.name}</td>
                          <td style={td}>{f2(a?.now)}</td>
                          <td style={td}>{a?.base == null ? 'n/a' : `${f2(a.base)} (${a.years})`}</td>
                          <td style={{ ...td, fontWeight: 600, color: a?.z == null ? 'var(--text-body)' : a.z <= -0.75 ? 'var(--warn-text)' : a.z >= 0.75 ? 'var(--ok-text)' : 'var(--text-body)' }}>{sgn(a?.anom)}</td>
                          <td style={td}>{a?.z == null ? 'n/a' : sgn(a.z)}</td>
                          <td style={td}>{a?.years ? `${a.lower} of ${a.years}` : 'n/a'}</td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
              {ano.indices.ndvi?.z != null && (
                <p style={{ margin: 0, fontSize: 13, lineHeight: 1.5 }}>
                  NDVI reads as <strong>{zWord(ano.indices.ndvi.z)}</strong> for {p.label} {year}{inProgress ? ' so far' : ''}
                  {' '}({sgn(ano.indices.ndvi.z)} standard deviations; greener than in {ano.indices.ndvi.lower} of {ano.indices.ndvi.years} other years).
                </p>
              )}
              <div><button type="button" onClick={save}
                           style={{ background: 'var(--bg-elevated)', color: 'var(--accent-text)', border: '1px solid var(--info-border)', borderRadius: 8, padding: '5px 10px', fontWeight: 600, cursor: 'pointer', minHeight: 32, fontSize: 12.5 }}>
                Download the series (CSV, all twelve indices)
              </button></div>
            </>
          )}
          <p style={{ margin: 0, ...lbl, lineHeight: 1.5 }}>
            Each view is the mean over the {e.shape === 'boundary' ? 'boundary' : 'circle'} on a day when at least 60% of it was clear of clouds
            (Copernicus Sentinel-2 L2A with Cloud Score+, computed nightly on Google Earth Engine). The anomaly compares the dekads seen this
            year with the same dekads of the other years since 2019; its z is in standard deviations of those years. The other years may have
            had another crop, fallow or a different sowing date.
          </p>
        </>
      )}
    </section>
  )
}
