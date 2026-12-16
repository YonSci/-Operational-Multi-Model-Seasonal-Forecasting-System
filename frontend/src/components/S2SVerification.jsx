// The rain verification verdict of a forecast run's weather model (scripts/validate_s2s.py ->
// config/s2s_verification.json, carried in the forecast-run index and the crop outlook's run list as "verification":
// status, skill_weeks, label). Shown beside the Experimental notes; nothing when a run has no verdict.
export const S2S_DOC_URL = 'https://github.com/YonSci/-Operational-Multi-Model-Seasonal-Forecasting-System/blob/main/S2S_VALIDATION.md'

export default function VerificationNote({ v, prefix = 'Tested on past seasons' }) {
  if (!v?.label) return null
  return (
    <span>
      <strong>{prefix}:</strong> {v.label}{' '}
      <a href={S2S_DOC_URL} target="_blank" rel="noreferrer" style={{ color: 'inherit', textDecoration: 'underline' }}>How it was tested</a>
    </span>
  )
}

// "1 Oct: adds skill; 17 Oct: no skill shown" from the crop hindcast verdicts of one site and crop
export const cropVerdictText = (byStart, fmt) =>
  Object.entries(byStart ?? {}).map(([md, verdict]) => `${fmt(md)}: ${verdict}`).join('; ')
