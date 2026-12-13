// Counts one reader per novel per day on pages that Cloudflare serves as static files.
// Those pages never reach the app, so this replaces the count the app does when it
// renders a page. One small request per novel per day per browser, nothing else.
(function () {
  var script = document.currentScript;
  var id = script && script.getAttribute('data-novel');
  if (!id || !/^[0-9]+$/.test(id)) return;
  var day = new Date().toISOString().slice(0, 10);
  var key = 'tdv_view_' + id;
  try {
    if (localStorage.getItem(key) === day) return;
    localStorage.setItem(key, day);
  } catch (e) { /* private mode: count anyway, the server deduplicates too */ }
  var url = '/api/views/' + id;
  if (navigator.sendBeacon && navigator.sendBeacon(url)) return;
  if (window.fetch) window.fetch(url, { method: 'POST', keepalive: true, credentials: 'same-origin' }).catch(function () {});
})();
