import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// base "./": served from a GitHub Pages subpath; HashRouter keeps routes client-side.
export default defineConfig({
  base: './',
  plugins: [react()],
})
