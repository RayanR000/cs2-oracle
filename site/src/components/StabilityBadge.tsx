import type { Stability } from '../data'
import { STABILITY_NAME } from '../stability'

export const StabilityBadge = ({ label, small }: { label: Stability; small?: boolean }) => (
  <span className={`badge ${label}${small ? ' small' : ''}`}>{STABILITY_NAME[label]}</span>
)
