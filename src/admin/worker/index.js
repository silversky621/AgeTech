// 관리자 웹 Cloudflare Worker.
// 정적 파일(dist)은 Cloudflare가 바로 내주고, /api/* 요청만 이 코드가 받는다(wrangler.jsonc의 run_worker_first).
// /api/v1/* 를 운영 API로 그대로 넘기므로 브라우저는 같은 주소로만 통신하고, 백엔드 CORS 설정이 필요 없다.
const API_ORIGIN = 'https://agetech-api.jaychoi.dev'
const NO_STORE_HEADERS = ['Cache-Control', 'CDN-Cache-Control', 'Cloudflare-CDN-Cache-Control']

export default {
  async fetch(request) {
    const url = new URL(request.url)
    if (!url.pathname.startsWith('/api/v1/')) {
      return new Response('Not Found', { status: 404, headers: { 'Cache-Control': 'no-store' } })
    }
    // 방법·헤더(Authorization 포함)·본문을 그대로 옮기고, 주소만 운영 API로 바꾼다.
    const forwarded = new Request(API_ORIGIN + url.pathname + url.search, request)
    // Cloudflare Access 로그인 쿠키와 확인 토큰은 이 관리자 웹용이라 운영 API로 넘기지 않는다.
    forwarded.headers.delete('Cookie')
    forwarded.headers.delete('Cf-Access-Jwt-Assertion')
    const upstream = await fetch(forwarded, { redirect: 'manual' })
    const response = new Response(upstream.body, upstream)
    // 로그인·토큰·관리 응답은 브라우저와 CDN 어디에도 캐시하지 않는다.
    for (const name of NO_STORE_HEADERS) response.headers.set(name, 'no-store')
    return response
  },
}
