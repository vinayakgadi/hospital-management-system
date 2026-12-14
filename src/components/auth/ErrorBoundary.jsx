import { Component } from 'react'
import { AlertCircle, RefreshCw, LogOut } from 'lucide-react'
import { extractErrorMessage } from '../../utils/errorUtils.js'

export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props)
    this.state = { hasError: false, error: null }
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, error }
  }

  componentDidCatch(error, errorInfo) {
    console.error('[HealthPulse UI ErrorBoundary]', error, errorInfo)
  }

  handleReload = () => {
    window.location.reload()
  }

  handleResetSession = () => {
    try {
      localStorage.removeItem('healthpulse_token')
      localStorage.removeItem('healthpulse_auth')
      sessionStorage.removeItem('healthpulse_token')
      sessionStorage.removeItem('healthpulse_auth')
      sessionStorage.removeItem('hp_firebase_mock_user')
    } catch {
      // ignore storage errors
    }
    window.location.href = '/login'
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="min-vh-100 d-flex flex-column justify-content-center align-items-center bg-light p-4">
          <div className="card border-0 shadow-sm rounded-4 p-4 p-md-5 text-center" style={{ maxWidth: '480px', width: '100%' }}>
            <div className="d-inline-flex p-3 rounded-circle bg-danger bg-opacity-10 text-danger mx-auto mb-3">
              <AlertCircle size={32} />
            </div>
            <h4 className="fw-bold text-dark mb-2">Unable to Render View</h4>
            <p className="text-muted small mb-4">
              {extractErrorMessage(
                this.state.error,
                'An unexpected error occurred while loading the dashboard.'
              )}
            </p>
            <div className="d-flex flex-wrap justify-content-center gap-2">
              <button
                type="button"
                onClick={this.handleReload}
                className="btn btn-primary rounded-pill px-4 d-inline-flex align-items-center gap-2"
              >
                <RefreshCw size={16} />
                <span>Reload Page</span>
              </button>
              <button
                type="button"
                onClick={this.handleResetSession}
                className="btn btn-outline-secondary rounded-pill px-4 d-inline-flex align-items-center gap-2"
              >
                <LogOut size={16} />
                <span>Return to Login</span>
              </button>
            </div>
          </div>
        </div>
      )
    }

    return this.props.children
  }
}
