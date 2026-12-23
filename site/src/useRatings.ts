import { useOutletContext } from 'react-router-dom'

/** Whether this build carries ratings; false until meta.json says so. */
export const useRatings = () => useOutletContext<boolean>()
