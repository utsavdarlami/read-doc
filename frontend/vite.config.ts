import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  // Extra hostnames the dev server answers to, e.g. a Tailscale machine name.
  server: { allowedHosts: process.env.VITE_ALLOWED_HOSTS?.split(',') },
})
