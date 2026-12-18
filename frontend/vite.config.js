import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// The API port can be changed with MAS_API_PORT (default 8000), e.g. when port 8000 is taken.
const API_PORT = process.env.MAS_API_PORT || '8000';

export default defineConfig({
  plugins: [react()],
  server: {
    port: 3000,
    host: '0.0.0.0',
    proxy: {
      '/api': {
        target: `http://127.0.0.1:${API_PORT}`,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
      '/ws': {
        target: `ws://127.0.0.1:${API_PORT}`,
        ws: true,
      },
    },
  },
});
