import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  // Cloudflare 배포(`vite build --mode cloudflare`)는 API를 같은 주소(/api/v1/*)로 부르고,
  // Worker(worker/index.js)가 운영 API로 넘긴다. Vite는 이 설정을 읽은 뒤 환경변수를 불러온다.
  if (mode === 'cloudflare') process.env.VITE_API_SAME_ORIGIN_PROXY = 'true'
  return {
    plugins: [react()],
  }
})
