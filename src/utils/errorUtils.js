/**
 * Safely normalizes any thrown error or Axios/Vercel error payload
 * into a human-readable string so React never receives an object
 * (e.g. Vercel's { code, message }) as a JSX child (React Error #31).
 */
export function extractErrorMessage(err, fallback = 'An unexpected error occurred.') {
  if (!err) return fallback
  if (typeof err === 'string') return err.trim() || fallback

  const candidates = [
    err?.response?.data?.error,
    err?.response?.data?.message,
    err?.response?.data,
    err?.error,
    err?.message,
  ]

  for (const raw of candidates) {
    if (!raw) continue
    if (typeof raw === 'string') {
      const trimmed = raw.trim()
      // Avoid dumping raw HTML error pages into alert banners
      if (trimmed && !trimmed.startsWith('<!DOCTYPE') && !trimmed.startsWith('<html')) {
        return trimmed
      }
      continue
    }
    if (typeof raw === 'object') {
      if (typeof raw.message === 'string' && raw.message.trim()) {
        return raw.code ? `${raw.message.trim()} (${raw.code})` : raw.message.trim()
      }
      if (typeof raw.error === 'string' && raw.error.trim()) {
        return raw.error.trim()
      }
      if (typeof raw.code === 'string' && raw.code.trim()) {
        return raw.code.trim()
      }
    }
  }

  return fallback
}
