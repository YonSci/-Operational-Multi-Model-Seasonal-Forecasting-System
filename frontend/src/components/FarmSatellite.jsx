// Crop health for a farm from Sentinel-2 (lib/sentinel2.js, loaded only when asked for): the newest clear view with
// twelve vegetation indices over the farm (any of them mapped on the farm, all of them downloadable as CSV), and NDVI
// in the same weeks of the past five years.
// Downloads go straight from the browser to the public archive on AWS; nothing about the farm is sent elsewhere.
import { useEffect, useRef, useState } from 'react'

const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const fd = iso => { const [y, m, d] = String(iso).slice(0, 10).split('-').map(Number); return `${d} ${MON[m - 1]} ${y}` }
const daysAgo = iso => Math.round((Date.now() - new Date(`${iso}T12:00:00Z`)) / 86400000)
const f2 = v => (v == null ? 'n/a' : v.toFixed(2))
const btn = { background: 'var(--bg-elevated)', color: 'var(--accent-text)', border: '1px solid var(--info-border)', borderRadius: 8, padding: '5px 10px',
              fontWeight: 600, cursor: 'pointer', minHeight: 32, fontSize: 12.5 }
const lbl = { fontSize: 12, color: 'var(--text-meta)' }

export const ndviWord = v => (v < 0.2 ? 'bare soil or very sparse cover' : v < 0.35 ? 'sparse or young vegetation' : v < 0.5 ? 'moderate green cover'
                              : v < 0.7 ? 'dense green cover' : 'very dense green cover')

// results per farm outline, kept for the visit (a second look costs no download)
const cache = new Map()
const keyOf = farm => JSON.stringify(farm.geometry)

function Row({ k, v, note }) {
  return (
    <div style={{ display: 'flex', gap: 8, fontSize: 13, lineHeight: 1.45 }}>
      <span style={{ flex: 1, color: 'var(--text-meta)' }}>{k}</span>
      <span style={{ fontWeight: 600, color: 'var(--heading)', textAlign: 'right' }}>{v}{note ? <span style={{ fontWeight: 400, color: 'var(--text-meta)' }}> {note}</span> : null}</span>
    </div>
  )
}

function Legend({ ramp, ix }) {
  const stops = ramp.map(([v, c]) => `rgb(${c.join(',')}) ${v * 100}%`).join(', ')
  const [lo, hi] = ix.range
  const low = ix.ramp === 'water' ? 'dry' : ix.key === 'nbr' ? 'burned or bare' : 'bare'
  const high = ix.ramp === 'water' ? 'moist leaves' : 'dense green'
  return (
    <div aria-label={`${ix.name} colours`} style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
      <div style={{ height: 10, borderRadius: 3, background: `linear-gradient(90deg, ${stops})` }}/>
      <div style={{ display: 'flex', justifyContent: 'space-between', ...lbl, fontSize: 11 }}>
        <span>{lo} {low}</span><span>{+((lo + hi) / 2).toFixed(2)}</span><span>{hi} {high}</span>
      </div>
      <div style={{ ...lbl, fontSize: 11 }}>Grey: cloud or shadow in this view</div>
    </div>
  )
}

function Comparison({ now, past }) {
  const got = past.filter(p => !p.none && p.ndvi)
  if (!got.length) return <p style={{ margin: 0, fontSize: 13 }}>No clear view of the farm in the same weeks of the past five years.</p>
  const lower = got.filter(p => now > p.ndvi.mean).length
  const s = [...got.map(p => p.ndvi.mean)].sort((a, b) => a - b)
  const med = s.length % 2 ? s[(s.length - 1) / 2] : (s[s.length / 2 - 1] + s[s.length / 2]) / 2
  const diff = now - med
  const verdict = lower === got.length ? `Greener than in all ${got.length} past years with a clear view at this time.`
    : lower === 0 ? `Less green than in all ${got.length} past years with a clear view at this time.`
    : `Greener than in ${lower} of ${got.length} past years with a clear view at this time.`
  const unusual = diff <= -0.1 && lower <= 1
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
      {past.map(p => (
        <Row key={p.year} k={p.none ? `${p.year}` : `${p.year} (${fd(p.date).replace(/ \d{4}$/, '')})`}
             v={p.none ? 'no clear view' : `NDVI ${f2(p.ndvi.mean)}`}/>
      ))}
      <Row k="This season" v={`NDVI ${f2(now)}`} note={`(${diff >= 0 ? '+' : ''}${f2(diff)} against the past years' median)`}/>
      <p style={{ margin: '4px 0 0', fontSize: 13, lineHeight: 1.5, color: unusual ? 'var(--warn-text)' : 'var(--text-body)' }}>
        {verdict}{unusual ? ' This is a possible vegetation anomaly. The satellite cannot tell its cause (a dry spell, late sowing, an early harvest, pests or a different crop): check in the field.' : ''}
      </p>
      <p style={{ margin: 0, ...lbl, lineHeight: 1.5 }}>The past years may have had another crop, fallow or a different sowing date on this land.</p>
    </div>
  )
}

// All twelve indices for the view: farm mean and the range across the farm; a row's Map button shows it on the farm
function IndexTable({ L, indices, shown, onShow }) {
  const th = { textAlign: 'left', fontWeight: 600, color: 'var(--text-meta)', padding: '3px 4px', fontSize: 11.5, borderBottom: '1px solid var(--border-primary)' }
  const td = { padding: '4px', fontSize: 12.5, borderBottom: '1px solid var(--border-primary)', verticalAlign: 'top' }
  return (
    <div style={{ overflowX: 'auto' }}>
      <table style={{ width: '100%', borderCollapse: 'collapse' }}>
        <thead>
          <tr><th style={th}>Index</th><th style={th}>What it shows</th><th style={{ ...th, textAlign: 'right' }}>Farm mean</th>
              <th style={{ ...th, textAlign: 'right' }}>Range</th><th style={th}><span className="sr-only">Map</span></th></tr>
        </thead>
        <tbody>
          {indices.map(ix => {
            const v = L[ix.key]
            const on = shown === ix.key
            return (
              <tr key={ix.key} style={{ background: on ? 'var(--bg-elevated)' : 'transparent' }}>
                <td style={{ ...td, fontWeight: 700, color: 'var(--heading)', whiteSpace: 'nowrap' }}>{ix.name}</td>
                <td style={td}>{ix.purpose}<div style={{ ...lbl, fontSize: 11 }}>{ix.bands}</div></td>
                <td style={{ ...td, textAlign: 'right', fontWeight: 600, color: 'var(--heading)' }}>{f2(v?.mean)}</td>
                <td style={{ ...td, textAlign: 'right', whiteSpace: 'nowrap', color: 'var(--text-meta)' }}>{v ? `${f2(v.p10)} to ${f2(v.p90)}` : ''}</td>
                <td style={{ ...td, textAlign: 'right' }}>
                  {v && (
                    <button type="button" aria-pressed={on} onClick={() => onShow(ix.key)} title={`Show ${ix.name} on the map`}
                            style={{ ...btn, minHeight: 26, padding: '2px 8px', fontSize: 11.5, whiteSpace: 'nowrap',
                                     ...(on ? { background: 'var(--btn-primary)', color: '#fff', border: 0 } : {}) }}>
                      {on ? 'On map' : 'Map'}
                    </button>
                  )}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

// the indices of the view as a CSV file
function downloadCSV(farm, L, indices) {
  const q = t => `"${String(t).replace(/"/g, '""')}"`
  const r4 = v => (v == null ? '' : v.toFixed(4))
  const rows = [['farm', 'date', 'scene', 'index', 'what_it_shows', 'bands', 'mean', 'p10', 'median', 'p90', 'clear_pixels', 'pixel_m'].join(',')]
  for (const ix of indices) {
    const v = L[ix.key]
    rows.push([q(farm.name ?? ''), L.date, L.id, ix.name, q(ix.purpose), q(ix.bands), r4(v?.mean), r4(v?.p10), r4(v?.p50), r4(v?.p90), v?.n ?? 0, L.res].join(','))
  }
  const url = URL.createObjectURL(new Blob([rows.join('\n') + '\n'], { type: 'text/csv' }))
  const a = document.createElement('a')
  a.href = url
  a.download = `${String(farm.name ?? 'farm').replace(/[^A-Za-z0-9_-]+/g, '_')}_indices_${L.date}.csv`
  document.body.appendChild(a); a.click(); a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 2000)
}

export default function FarmSatellite({ farm, onImage, onResult }) {
  const key = keyOf(farm)
  const [st, setSt] = useState(() => cache.get(key) ?? {})
  const [busy, setBusy] = useState(null)       // 'latest' | 'past' | null
  const [msg, setMsg] = useState(null)
  const [showMap, setShowMap] = useState(true)
  const [shown, setShown] = useState('ndvi')    // the index on the map
  const [s2lib, setS2lib] = useState(null)      // { INDICES, RAMPS } once lib/sentinel2 is loaded
  const abort = useRef(null)
  useEffect(() => {
    setSt(cache.get(key) ?? {}); setMsg(null); setBusy(null)
    return () => abort.current?.abort()
  }, [key])
  useEffect(() => {
    const L = st.latest
    const img = L?.imageOf ? L.imageOf(shown) : (shown === 'ndvi' ? L?.image : null)
    onImage(showMap && img ? img : null)
  }, [st.latest, showMap, shown, onImage])
  useEffect(() => { onResult?.(st.latest ? st : null) }, [st, onResult])
  const save = patch => setSt(s => { const n = { ...s, ...patch }; cache.set(key, n); return n })

  async function check() {
    abort.current?.abort()
    const ac = new AbortController(); abort.current = ac
    setBusy('latest'); setMsg('Looking for the newest clear view of the farm...')
    try {
      const s2 = await import('../lib/sentinel2')
      setS2lib(s2)
      const r = await s2.latestHealth(farm.geometry, farm.bounds, { signal: ac.signal,
        progress: p => setMsg(`Checking clouds over the farm in Sentinel-2 views: ${p.checked + 1} of ${p.total}...`) })
      save({ latest: r, past: null }); setMsg(null)
    } catch (e) {
      if (e?.name !== 'AbortError') setMsg(`The satellite data could not be read: ${e.message ?? e}. Try again later.`)
    } finally { if (abort.current === ac) setBusy(null) }
  }
  async function compare() {
    abort.current?.abort()
    const ac = new AbortController(); abort.current = ac
    setBusy('past'); setMsg('Looking for clear views in the same weeks of the past five years...')
    try {
      const s2 = await import('../lib/sentinel2')
      const past = await s2.pastYears(farm.geometry, farm.bounds, st.latest.date, { signal: ac.signal,
        progress: p => setMsg(`Past years: ${p.done} of ${p.total} done...`) })
      save({ past }); setMsg(null)
    } catch (e) {
      if (e?.name !== 'AbortError') setMsg(`The past years could not be read: ${e.message ?? e}. Try again later.`)
    } finally { if (abort.current === ac) setBusy(null) }
  }
  useEffect(() => { if (st.latest && !s2lib) import('../lib/sentinel2').then(m => setS2lib(m)) }, [st.latest, s2lib])

  const L = st.latest
  const big = farm.ha > 2000
  const indices = s2lib?.INDICES ?? []
  const ix = indices.find(x => x.key === shown) ?? indices[0]
  return (
    <section aria-label="Crop health from satellite" style={{ border: '1px solid var(--border-primary)', borderRadius: 10, padding: '10px 12px', display: 'flex', flexDirection: 'column', gap: 6 }}>
      <div style={{ fontWeight: 700, color: 'var(--heading)', fontSize: 14 }}>Crop health from satellite (Sentinel-2, 10 m)</div>
      {!L && !busy && (
        <>
          <p style={{ margin: 0, fontSize: 13, lineHeight: 1.5 }}>
            How green the farm is in the newest Sentinel-2 view without clouds over it, mapped on the farm, and how that compares with
            the same weeks of past years. This reads the farm itself, not the forecast cell.
          </p>
          <div><button type="button" style={btn} onClick={check}>Check crop health (downloads up to {big ? '40' : '12'} MB)</button></div>
        </>
      )}
      {msg && <p role="status" style={{ margin: 0, fontSize: 13, color: busy ? 'var(--accent-text)' : 'var(--bad-text)' }}>{msg}</p>}
      {busy && <div><button type="button" style={btn} onClick={() => { abort.current?.abort(); setBusy(null); setMsg(null) }}>Stop</button></div>}
      {L?.none && (
        <>
          <p style={{ margin: 0, fontSize: 13, lineHeight: 1.5 }}>
            <strong>Insufficient data:</strong> clouds covered the farm in every Sentinel-2 view from {fd(L.from)} to {fd(L.to)}
            ({L.tried.length} views checked).
          </p>
          <div><button type="button" style={btn} onClick={check} disabled={!!busy}>Check again</button></div>
        </>
      )}
      {L && !L.none && (
        <>
          <Row k="Newest clear view" v={fd(L.date)} note={`(${daysAgo(L.date)} days ago; ${Math.round(L.clear * 100)}% of the farm clear)`}/>
          <Row k="NDVI (greenness), farm mean" v={f2(L.ndvi?.mean)} note={L.ndvi ? `(${f2(L.ndvi.p10)}-${f2(L.ndvi.p90)} across the farm)` : ''}/>
          {L.ndvi && <p style={{ margin: 0, fontSize: 13 }}>Reads as {ndviWord(L.ndvi.mean)}.</p>}
          {L.low != null && (
            <Row k="Part of the farm much less green than the rest" v={`${Math.round(L.low * 100)}%`}
                 note="(NDVI under 75% of the farm's median)"/>
          )}
          {L.low != null && L.low >= 0.15 && (
            <p style={{ margin: 0, fontSize: 13, lineHeight: 1.5, color: 'var(--warn-text)' }}>
              Patches of the farm are much less green than the rest (brown or yellow on the map). They may be bare, later sown, or stressed: worth a look in the field.
            </p>
          )}
          {daysAgo(L.date) > 20 && <p style={{ margin: 0, fontSize: 12.5, color: 'var(--caution-text)' }}>This view is {daysAgo(L.date)} days old: clouds hid the farm since.</p>}
          {indices.length > 0 && (
            <>
              <div style={{ fontWeight: 700, color: 'var(--heading)', fontSize: 13, marginTop: 4 }}>Vegetation indices in this view</div>
              <IndexTable L={L} indices={indices} shown={showMap ? shown : null} onShow={k => { setShown(k); setShowMap(true) }}/>
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
                <button type="button" style={btn} onClick={() => downloadCSV(farm, L, indices)}>Download the indices (CSV)</button>
                {!L.imageOf && <span style={lbl}>Check again to map indices other than NDVI.</span>}
              </div>
            </>
          )}
          {L.image && (
            <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 13 }}>
              <input type="checkbox" checked={showMap} onChange={e => setShowMap(e.target.checked)}/> Show {ix?.name ?? 'NDVI'} on the map
            </label>
          )}
          {L.image && showMap && ix && <Legend ramp={s2lib.RAMPS[ix.ramp]} ix={ix}/>}
          {!st.past && busy !== 'past' && (
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              <button type="button" style={btn} onClick={compare} disabled={!!busy}>Compare with the past 5 years (up to {big ? '60' : '20'} MB)</button>
              <button type="button" style={btn} onClick={check} disabled={!!busy}>Check again</button>
            </div>
          )}
          {st.past && L.ndvi && <Comparison now={L.ndvi.mean} past={st.past}/>}
        </>
      )}
      <p style={{ margin: 0, ...lbl, lineHeight: 1.5 }}>
        Copernicus Sentinel-2 L2A, from the Earth Search catalogue (Element 84) on AWS Open Data; clouds from the scene classification.
        Greenness shows the state of the vegetation, not its cause, and cannot by itself tell a pest, a disease or a lack of fertiliser.
        The range is the 10th to 90th percentile of the farm&apos;s clear pixels.
      </p>
    </section>
  )
}
