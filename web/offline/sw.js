// Only cache the shopping list shell. Never intercept the main app or its API.
const cacheName = 'shelfcheck-list-v1'
const files = ['index.html','list.js','icon.svg','app.webmanifest'].map(name => new URL(name,self.registration.scope).href)
self.addEventListener('install', event => event.waitUntil(
  caches.open(cacheName).then(cache => cache.addAll(files)).then(() => self.skipWaiting())
))
self.addEventListener('fetch', event => {
  if (files.includes(event.request.url)) event.respondWith(
    caches.open(cacheName).then(cache => cache.match(event.request)).then(hit => hit || fetch(event.request))
  )
})
