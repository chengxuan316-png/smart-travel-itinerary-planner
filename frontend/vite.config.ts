import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // Lets the app call the backend on its own origin (VITE_API_BASE_URL=""),
    // for browsers that block a page from reaching another local port.
    proxy: { '/api': 'http://localhost:8000' },
  },
})
