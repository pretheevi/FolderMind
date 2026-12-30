import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'
import tailwindcss from '@tailwindcss/vite'

// https://vite.dev/config/
export default defineConfig({
  // the server accepts requests from this port only, see allow_origins in server/main.py
  // /api goes on to the server, so the browser sees one address for both
  server: { port: 5174, strictPort: true, proxy: { '/api': { target: 'http://127.0.0.1:8000' } } },
  plugins: [react(), tailwindcss()],
})
