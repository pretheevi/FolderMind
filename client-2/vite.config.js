import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'
import tailwindcss from '@tailwindcss/vite'

// https://vite.dev/config/
export default defineConfig({
  devtools: {
    // Remove this `apply` property to enable devtools for build as well
    apply: 'serve',
  },
  // the original client keeps 5173, so both can run at the same time
  server: { port: 5174, strictPort: true },
  plugins: [react(), tailwindcss()],
})
