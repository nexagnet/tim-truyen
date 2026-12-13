/* Service worker: static assets stay fast, and chapters being read (plus the next few) work offline.
   It never touches the API, the admin or account pages. Bump VERSION to drop every old cache. */
const VERSION = 'v4';
const STATIC = 'tdv-static-' + VERSION;
const CHAPTERS = 'tdv-chapters-' + VERSION;
const MAX_CHAPTERS = 40;
const PRECACHE = ['/offline', '/static/css/app.css', '/static/css/site.css', '/static/js/app.js', '/static/js/site.js', '/static/js/search.js',
    '/static/js/lucide-lite.js', '/static/brand/logo-mark.svg', '/static/brand/favicon.svg', '/static/brand/icon-192.png'];
const NEVER = /^\/(api|admin|dang-nhap|tai-khoan|xac-minh-email|dat-lai-mat-khau|quen-mat-khau|health|sw\.js)/;
const CHAPTER_PAGE = /^\/truyen\/[a-z0-9-]*\d+\/chuong-\d+$/;

self.addEventListener('install', (event) => {
    event.waitUntil(caches.open(STATIC).then((cache) => cache.addAll(PRECACHE)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (event) => {
    event.waitUntil(
        caches.keys()
            .then((names) => Promise.all(names.filter((n) => n.startsWith('tdv-') && n !== STATIC && n !== CHAPTERS).map((n) => caches.delete(n))))
            .then(() => self.clients.claim())
    );
});

async function trim(cache) {
    const keys = await cache.keys();
    for (let i = 0; i < keys.length - MAX_CHAPTERS; i++) await cache.delete(keys[i]);  // oldest first
}

async function remember(request, response) {
    if (!response || !response.ok || response.redirected) return;
    const cache = await caches.open(CHAPTERS);
    await cache.put(request, response);
    await trim(cache);
}

self.addEventListener('fetch', (event) => {
    const request = event.request;
    if (request.method !== 'GET') return;
    const url = new URL(request.url);
    if (url.origin !== self.location.origin || NEVER.test(url.pathname)) return;

    // Styles and scripts change with each release: fetch fresh, fall back to the cache when offline.
    if (url.pathname.startsWith('/static/') && /\.(css|js)$/.test(url.pathname)) {
        event.respondWith(caches.open(STATIC).then(async (cache) => {
            try {
                const response = await fetch(request);
                if (response.ok) cache.put(request, response.clone());
                return response;
            } catch (error) {
                // Pages ask for /static/x.css?v=<hash>; offline, any cached copy of x.css will do.
                return (await cache.match(request)) || (await cache.match(request, {ignoreSearch: true})) || Response.error();
            }
        }));
        return;
    }

    if (url.pathname.startsWith('/static/')) {
        event.respondWith(caches.open(STATIC).then(async (cache) => {
            const cached = await cache.match(request);
            const refresh = fetch(request).then((response) => { if (response.ok) cache.put(request, response.clone()); return response; });
            return cached || refresh;
        }));
        return;
    }

    if (request.mode === 'navigate') {
        event.respondWith((async () => {
            try {
                const response = await fetch(request);
                if (CHAPTER_PAGE.test(url.pathname)) event.waitUntil(remember(request, response.clone()));
                return response;
            } catch (error) {
                const cached = await caches.match(request, {cacheName: CHAPTERS});
                return cached || (await caches.match('/offline')) || Response.error();
            }
        })());
    }
});

self.addEventListener('message', (event) => {
    const data = event.data || {};
    if (data.type === 'clear') {
        event.waitUntil(caches.delete(CHAPTERS));
    } else if (data.type === 'prefetch' && Array.isArray(data.urls)) {
        const paths = data.urls.filter((p) => typeof p === 'string' && CHAPTER_PAGE.test(p)).slice(0, 5);
        event.waitUntil(Promise.all(paths.map(async (path) => {
            const request = new Request(path, {credentials: 'same-origin'});
            if (await caches.match(request, {cacheName: CHAPTERS})) return;
            try { await remember(request, await fetch(request)); } catch (error) { /* offline: try again next time */ }
        })));
    }
});
