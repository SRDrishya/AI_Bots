import { useEffect, useState } from 'react'

// The browser's own locale and time zone, e.g. "Fri, 4 Dec" and "1:45:12 pm".
const DATE_FORMAT = new Intl.DateTimeFormat(undefined, { weekday: 'short', day: 'numeric', month: 'short' })
const FULL_DATE_FORMAT = new Intl.DateTimeFormat(undefined, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })
const TIME_FORMAT = new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit', second: '2-digit' })

/** Today's date and the current time, ticking every second. Shown in the header. */
export default function LiveClock() {
  const [now, setNow] = useState(() => new Date())

  useEffect(() => {
    let timer
    // Tick on the second boundary so the seconds change in step with the system clock.
    const tick = () => {
      setNow(new Date())
      timer = setTimeout(tick, 1000 - (Date.now() % 1000))
    }
    timer = setTimeout(tick, 1000 - (Date.now() % 1000))
    return () => clearTimeout(timer)
  }, [])

  return (
    // Not announced by screen readers every second; it's read when focused or reached.
    <time className="live-clock" dateTime={now.toISOString()} title={FULL_DATE_FORMAT.format(now)}>
      <span className="clock-date">{DATE_FORMAT.format(now)}</span>
      <span className="clock-time">{TIME_FORMAT.format(now)}</span>
    </time>
  )
}
