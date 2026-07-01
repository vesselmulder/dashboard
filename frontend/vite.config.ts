import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
// build: 2026-04-27
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/auth': 'http://127.0.0.1:8000',
      '/accounts': 'http://127.0.0.1:8000',
      '/categories': 'http://127.0.0.1:8000',
      '/characters': 'http://127.0.0.1:8000',
      '/dashboard': 'http://127.0.0.1:8000',
      '/backup': 'http://127.0.0.1:8000',
      '/boss-log': 'http://127.0.0.1:8000',
      '/offattack': 'http://127.0.0.1:8000',
      '/settings': 'http://127.0.0.1:8000',
      '/storage-profiles': 'http://127.0.0.1:8000',
      '/character-registry': 'http://127.0.0.1:8000',
      '/character-category-config': 'http://127.0.0.1:8000',
      '/api': 'http://127.0.0.1:8000',
    },
  },
})
