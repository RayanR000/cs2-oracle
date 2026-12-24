import type { RatingLabel } from '../data'
import { RATING_NAME } from '../ratings'

export const RatingBadge = ({ label }: { label: RatingLabel }) => (
  <span className={`badge ${label}`}>{RATING_NAME[label]}</span>
)
