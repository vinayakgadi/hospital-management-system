function formatObjectError(raw) {
  if (!raw || typeof raw !== 'object') return null

  if (Array.isArray(raw)) {
    const parts = raw
      .map((item) => (typeof item === 'string' ? item.trim() : formatObjectError(item)))
      .filter(Boolean)
    return parts.length > 0 ? parts.join(', ') : null
  }

  if (typeof raw.message === 'string' && raw.message.trim()) {
    const msg = raw.message.trim()
    return typeof raw.code === 'string' && raw.code.trim() ? `${msg} (${raw.code.trim()})` : msg
  }
  if (raw.message && typeof raw.message === 'object') {
    const nested = formatObjectError(raw.message)
    if (nested) return nested
  }
  if (typeof raw.error === 'string' && raw.error.trim()) {
    return raw.error.trim()
  }
  if (raw.error && typeof raw.error === 'object') {
    const nested = formatObjectError(raw.error)
    if (nested) return nested
  }
  if (typeof raw.detail === 'string' && raw.detail.trim()) {
    return raw.detail.trim()
  }
  if (typeof raw.code === 'string' && raw.code.trim()) {
    return raw.code.trim()
  }

  return null
}

/**
 * Safely normalizes any thrown error or Axios/Vercel error payload
 * into a human-readable string so React never receives an object
 * (e.g. Vercel's { code, message }) as a JSX child (React Error #31).
 */
export function extractErrorMessage(err, fallback = 'An unexpected error occurred.') {
  if (err === null || err === undefined) return fallback
  if (typeof err === 'string') {
    const trimmed = err.trim()
    return trimmed && !trimmed.startsWith('<!DOCTYPE') && !trimmed.startsWith('<html')
      ? trimmed
      : fallback
  }
  if (typeof err === 'number' || typeof err === 'boolean') {
    return String(err)
  }

  const candidates = [
    err?.response?.data?.error,
    err?.response?.data,
    err?.response?.data?.message,
    err?.error,
    err,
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
      const formatted = formatObjectError(raw)
      if (formatted) return formatted
    }
  }

  return fallback
}
