// The admin site: who uses this server, how much and from where. A separate page from the app, served on its own address
// that only the server's private network reaches (Caddyfile, :81).
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '../styles/index.css'
import './admin.css'
import { Admin } from './Admin'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Admin />
  </StrictMode>,
)
