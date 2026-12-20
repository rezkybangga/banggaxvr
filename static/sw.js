// Do not retain private pages or video data in the browser cache.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', event => event.waitUntil((async () => {
    for (const name of await caches.keys()) {
        if (name.startsWith('banggaxvr-cache-')) await caches.delete(name);
    }
    await self.clients.claim();
})()));
