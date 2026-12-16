import { staleDays } from '../data'

export function StaleBanner({ forecastDate }: { forecastDate: string }) {
  const days = staleDays(forecastDate, new Date())
  if (days <= 2) return null
  return <div className="banner">Data is {days} days old. The nightly update has not run since then.</div>
}
