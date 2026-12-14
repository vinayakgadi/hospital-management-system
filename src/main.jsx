import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import axios from 'axios'
import './index.css'
import App from './App.jsx'
import { extractErrorMessage } from './utils/errorUtils.js'

// Normalize structured error objects (e.g. Vercel's { code, message }) to strings
// so no component can trigger React Error #31 when rendering API errors.
axios.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error?.response?.data && typeof error.response.data === 'object') {
      const rawErr = error.response.data.error
      if (rawErr && typeof rawErr === 'object') {
        error.response.data.error = extractErrorMessage(error, 'Request failed.')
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
