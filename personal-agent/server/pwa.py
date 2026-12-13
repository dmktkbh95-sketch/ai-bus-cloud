"""PWA 최소 지원(서버 몫) — manifest·서비스 워커·아이콘을 서버가 문자열로 낸다.

앱 폴더(`app/**`)는 다른 작업이 만지므로 건드리지 않는다. 화면이 PWA로 설치되려면
`/manifest.webmanifest`와 `/sw.js`가 **같은 출처**에서 와야 하는데, 이 서버가 그 두 경로를
직접 문자열로 돌려주면 앱 파일을 고치지 않고도 설치 조건을 채운다(등록은 앱 화면 작업 몫).

캐시 전략
  - network-first: 먼저 네트워크를 시도하고, 실패했을 때만 캐시를 쓴다(로컬 서버가 켜져 있으면
    항상 새 화면이 보인다 — 낡은 화면이 먼저 보이지 않는다).
  - 오프라인 캐시는 **마지막 화면 1개**만 둔다(`haru-last-screen`). 화면마다 쌓지 않는다.
  - `/api/*`는 캐시하지 않는다(서버 DB가 원본이고, 낡은 응답을 보여 주면 거짓말이 된다).
"""

import json

APP_NAME = '하루'
APP_SHORT_NAME = '하루'
THEME_COLOR = '#16192C'
BACKGROUND_COLOR = '#F8F9FC'

MANIFEST = {
    'name': APP_NAME,
    'short_name': APP_SHORT_NAME,
    'description': '곁에 있는 개인 비서 하루',
    'start_url': '/',
    'scope': '/',
    'display': 'standalone',
    'orientation': 'portrait',
    'background_color': BACKGROUND_COLOR,
    'theme_color': THEME_COLOR,
    'lang': 'ko',
    'icons': [
        {'src': '/icon.svg', 'sizes': 'any', 'type': 'image/svg+xml', 'purpose': 'any maskable'},
    ],
}

# 설치는 되지만 화면이 서비스 워커를 등록해야 실제 오프라인이 된다(앱 화면 작업에서 등록).
SERVICE_WORKER = """'use strict';
// 하루 서비스 워커 — network-first, 오프라인일 때 마지막 화면 1개.
const CACHE = 'haru-shell-v1';
const LAST_SCREEN = '/__last-screen';

self.addEventListener('install', (event) => {
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key)));
    await self.clients.claim();
  })());
});

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  // API는 서버가 원본이다 — 캐시하지 않고 네트워크 결과만 쓴다.
  if (url.pathname.startsWith('/api/')) return;

  event.respondWith((async () => {
    try {
      const response = await fetch(request);
      if (request.mode === 'navigate') {
        const cache = await caches.open(CACHE);
        await cache.put(LAST_SCREEN, response.clone());
      }
      return response;
    } catch (error) {
      if (request.mode === 'navigate') {
        const cache = await caches.open(CACHE);
        const last = await cache.match(LAST_SCREEN);
        if (last) return last;
      }
      throw error;
    }
  })());
});
"""

ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 192 192" role="img" aria-label="하루">
  <rect width="192" height="192" rx="44" fill="#16192C"/>
  <circle cx="96" cy="96" r="46" fill="none" stroke="#0072CE" stroke-width="14"/>
  <circle cx="96" cy="96" r="16" fill="#F8F9FC"/>
</svg>
"""


def manifest_text():
    return json.dumps(MANIFEST, ensure_ascii=False, indent=2)
