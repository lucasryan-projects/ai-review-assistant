import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import './styles.css'

const root = createRoot(document.getElementById('root')!)
if (import.meta.env.VITE_PRESENTATION_MODE === 'true') {
  void import('./PresentationReady').then(({ default: PresentationReady }) => {
    root.render(<StrictMode><PresentationReady><App /></PresentationReady></StrictMode>)
  })
} else {
  root.render(<StrictMode><App /></StrictMode>)
}
