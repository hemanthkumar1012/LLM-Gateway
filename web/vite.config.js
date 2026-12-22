import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const gateway = 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react()],
  server: {
    fs: { allow: ['..'] }, // the results page reads ../bench/*.json
    proxy: { '/v1': gateway, '/admin': gateway, '/demo': gateway, '/api': gateway },
  },
})
