import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import path from 'path'

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  // Libraries in chunks of their own: an upgrade of the Console's pages leaves
  // their file names unchanged, so browsers keep them; the chart and 3-D
  // libraries are fetched only by the pages that draw with them.
  // Into the Python package, which serves them (nomad/console/web).
  build: {
    outDir: path.resolve(__dirname, '../../nomad/console/web'),
    emptyOutDir: true,
    rollupOptions: {
      output: {
        // By package. The small helpers the app shares with the chart library
        // (clsx, react-is, ...) go with React: left unassigned, they land in
        // the charts chunk and every page would fetch it.
        manualChunks(id) {
          const pkg = id.match(/\/node_modules\/((?:@[^/]+\/)?[^/]+)\//)?.[1]
          if (!pkg) return undefined
          if (['react', 'react-dom', 'scheduler', 'react-router', 'react-router-dom', '@remix-run/router',
            'clsx', 'react-is', 'prop-types', 'tiny-invariant', 'use-sync-external-store'].includes(pkg)) return 'react'
          if (pkg === 'recharts' || pkg.startsWith('d3-') || ['victory-vendor', 'recharts-scale', 'react-smooth',
            'decimal.js-light', 'internmap', 'eventemitter3', 'lodash', 'fast-equals'].includes(pkg)) return 'charts'
          if (pkg === 'three') return 'three'
          return undefined
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
})
