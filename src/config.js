// HealthPulse Backend API Configuration
// Defaults to same-origin ('') so Vercel rewrites (/api/* -> backend) and Vite dev proxy work seamlessly.
// Set VITE_API_BASE_URL (e.g. http://localhost:5000) only when targeting a separate backend origin.
export const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/+$/, '')

export default API_BASE_URL
