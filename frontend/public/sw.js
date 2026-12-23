// Lets HealAura open without internet, so the safety plan and helplines are
// always within reach. Only the app's own page, code and styles are kept here:
// never API answers, journal entries or anything else personal.
const CACHE = 'healaura-app'

async function keepApp(response) {
  const html = await response.clone().text()
  const files = [...html.matchAll(/(?:src|href)="(\/assets\/[^"]+)"/g)].map((m) => m[1])
  if (!files.length) return
  const cache = await caches.open(CACHE)
  // Files first, page last: a half-finished update must not replace a working copy.
  await Promise.all(files.map(async (f) => (await cache.match(f)) || cache.add(f)))
  await cache.put('/', response)
  for (const old of await cache.keys()) {
    const path = new URL(old.url).pathname
    if (path !== '/' && !files.includes(path)) await cache.delete(old)
  }
}

self.addEventListener('install', (event) => {
  self.skipWaiting()
  event.waitUntil(fetch('/', { cache: 'no-cache' }).then((r) => (r.ok ? keepApp(r) : undefined)))
})

self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()))

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url)
  if (event.request.method !== 'GET' || url.origin !== self.location.origin) return
  if (event.request.mode === 'navigate' && url.pathname === '/') {
    // Always the newest page when there is internet; the kept one when there isn't.
    event.respondWith(
      fetch(event.request)
        .then((response) => {
          if (response.ok) event.waitUntil(keepApp(response.clone()).catch(() => {}))
          return response
        })
        .catch(async () => (await caches.match('/')) || Response.error()),
    )
  } else if (url.pathname.startsWith('/assets/')) {
    // File names change with their content, so a kept copy is never out of date.
    event.respondWith(caches.match(event.request).then((kept) => kept || fetch(event.request)))
  }
})
