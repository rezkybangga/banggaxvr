// BanggaXVR Progressive Web App Service Worker
const CACHE_NAME = 'banggaxvr-cache-v2';

const STATIC_ASSETS = [
    '/manifest.json',
    '/static/manifest.json',
    '/static/icons/icon-192.png',
    '/static/icons/icon-512.png',
    '/static/icons/apple-touch-icon.png',
    'https://cdn.tailwindcss.com',
    'https://unpkg.com/lucide@latest',
    'https://cdn.jsdelivr.net/npm/alpinejs@3.x.x/dist/cdn.min.js',
    'https://fonts.googleapis.com/css2?family=Figtree:ital,wght@0,300..900;1,300..900&family=JetBrains+Mono:wght@400;500;600;700&display=swap'
];

// URLs that should NEVER be cached (live streams, real-time status, snapshots, PTZ, WebRTC)
const BYPASS_CACHE_PATTERNS = [
    '/video_feed',
    '/api/camera_snapshot',
    '/api/camera_statuses',
    '/api/viewer/frames',
    '/api/rtc',
    '/api/resource-nuvra',
    '/api/camera/',
    '/control_ptz',
    '/storage/videos'
];

// Install Event
self.addEventListener('install', (event) => {
    event.waitUntil(
        caches.open(CACHE_NAME).then((cache) => {
            return cache.addAll(STATIC_ASSETS).catch((err) => {
                console.warn('[PWA] Cache pre-fill partial warning:', err);
            });
        })
    );
    self.skipWaiting();
});

// Activate Event
self.addEventListener('activate', (event) => {
    event.waitUntil(
        caches.keys().then((keys) => {
            return Promise.all(
                keys.map((key) => {
                    if (key !== CACHE_NAME) {
                        return caches.delete(key);
                    }
                })
            );
        }).then(() => self.clients.claim())
    );
});

// Fetch Event
self.addEventListener('fetch', (event) => {
    const url = new URL(event.request.url);

    // 1. Bypass all live streams, MJPEG feeds, and real-time polling APIs
    if (BYPASS_CACHE_PATTERNS.some((pattern) => url.pathname.includes(pattern))) {
        return event.respondWith(fetch(event.request));
    }

    // 2. Only handle GET requests
    if (event.request.method !== 'GET') {
        return;
    }

    // 3. For navigation requests (HTML pages): Network First, fallback to cache
    if (event.request.mode === 'navigate') {
        event.respondWith(
            fetch(event.request)
                .then((networkResponse) => {
                    if (networkResponse && networkResponse.status === 200) {
                        const responseClone = networkResponse.clone();
                        caches.open(CACHE_NAME).then((cache) => {
                            cache.put(event.request, responseClone);
                        });
                    }
                    return networkResponse;
                })
                .catch(() => {
                    return caches.match(event.request).then((cachedResponse) => {
                        return cachedResponse || caches.match('/cctv-viewer');
                    });
                })
        );
        return;
    }

    // 4. For static assets (fonts, icons, scripts): Cache First, then network
    event.respondWith(
        caches.match(event.request).then((cachedResponse) => {
            if (cachedResponse) {
                return cachedResponse;
            }
            return fetch(event.request).then((networkResponse) => {
                if (networkResponse && networkResponse.status === 200 && networkResponse.type === 'basic') {
                    const responseClone = networkResponse.clone();
                    caches.open(CACHE_NAME).then((cache) => {
                        cache.put(event.request, responseClone);
                    });
                }
                return networkResponse;
            }).catch(() => {
                // If offline and request failed, return empty or cached
            });
        })
    );
});
