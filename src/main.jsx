import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import axios from 'axios'
import './index.css'
import App from './App.jsx'
import { extractErrorMessage } from './utils/errorUtils.js'

// Normalize structured error objects (e.g. Vercel's { code, message }) to strings
// so no component can trigger React Error #31 when rendering API errors.
axios.interceptors.response.use(
  (response) => {
    if (response?.data && typeof response.data === 'object' && !Array.isArray(response.data)) {
      if (response.data.error && typeof response.data.error === 'object') {
        response.data.error = extractErrorMessage(response.data.error, 'Request failed.')
      }
    }
    return response
  },
  (error) => {
    if (error?.response?.data && typeof error.response.data === 'object') {
      const data = error.response.data
      if (data.error && typeof data.error === 'object') {
        data.error = extractErrorMessage(error, 'Request failed.')
      } else if (!data.error && (typeof data.code === 'string' || typeof data.message === 'string')) {
        data.error = extractErrorMessage(error, 'Request failed.')
      }
      if (data.message && typeof data.message === 'object') {
        data.message = extractErrorMessage(data.message, 'Request failed.')
      }
    }
    return Promise.reject(error)
  }
)

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
