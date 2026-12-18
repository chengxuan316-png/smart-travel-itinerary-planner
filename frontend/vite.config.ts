import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    react(),
    {
      name: 'public-mapbox-token-only',
      configResolved({ env }) {
        const token = env.VITE_MAPBOX_TOKEN;
        if (token && !token.startsWith('pk.')) {
          throw new Error('VITE_MAPBOX_TOKEN must be a public Mapbox token (pk.).');
        }
      },
    },
  ],
  server: {
    // Lets the app call the backend on its own origin (VITE_API_BASE_URL=""),
    // for browsers that block a page from reaching another local port.
    proxy: { '/api': 'http://localhost:8000' },
  },
})
