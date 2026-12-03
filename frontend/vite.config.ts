import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  // Two pages: the app, and the admin site (src/admin).
  build: { rollupOptions: { input: ['index.html', 'admin.html'] } },
  // Extra hostnames the dev server answers to, e.g. a Tailscale machine name.
  server: { allowedHosts: process.env.VITE_ALLOWED_HOSTS?.split(',') },
})
