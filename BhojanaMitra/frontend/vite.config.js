import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// During development the UI runs on :5174 and forwards /api calls to the FastAPI backend on :8020.
// (5173 is left free for SpendLens.)
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5174,
    proxy: { '/api': 'http://127.0.0.1:8020' },
  },
})
