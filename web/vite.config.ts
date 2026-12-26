import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

export default defineConfig({
  plugins: [react()],
  // The lazily loaded map chunk is almost all MapLibre GL JS, which ships as one module.
  build: { chunkSizeWarningLimit: 1100 },
  server:{ host: '0.0.0.0', port: 5173, strictPort: true },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    unstubGlobals: true,
  },
})
