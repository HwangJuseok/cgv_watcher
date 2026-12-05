import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// 개발 중에는 /api 요청을 로컬 백엔드(api 프로세스)로 넘긴다. 운영에서는 FastAPI가 빌드 결과(dist)를 서빙.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: { '/api': process.env.API_ORIGIN ?? 'http://127.0.0.1:8000' },
  },
})
