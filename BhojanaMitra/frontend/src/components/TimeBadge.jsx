import { TIME_MESSAGES } from '../messages.js'

/** "⏱ 45 min" when the recipe states it, "⏱ 21+ min" when added up from the step times. */
export default function TimeBadge({ recipe, large = false }) {
  const { time_minutes: minutes, time_source: source } = recipe
  if (!minutes) return null
  return (
    <span
      className={`time-badge ${source} ${large ? 'large' : ''}`}
      title={TIME_MESSAGES.tooltip[source]}
      aria-label={TIME_MESSAGES.screenReader(minutes, source)}
    >
      <span aria-hidden="true">⏱ {TIME_MESSAGES.label(minutes, source)}</span>
    </span>
  )
}
