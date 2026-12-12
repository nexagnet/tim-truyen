// Serves pre-rendered public pages from Workers Static Assets and sends everything else
// (signed-in visitors, queries, writes, pages that were not exported) to the origin.

export interface Env {
  ASSETS: Fetcher;
  ORIGIN_SECRET?: string;
}

// Session cookies of the application (app/auth.py): their owners see personal pages.
const SESSION_COOKIE = /(?:^|;\s*)(?:tdv_session|tdv_user_session)=/;

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);
    const readOnly = request.method === "GET" || request.method === "HEAD";
    const personal = SESSION_COOKIE.test(request.headers.get("cookie") ?? "");

    if (readOnly && !personal && url.search === "") {
      const asset = await env.ASSETS.fetch(request);
      if (asset.status !== 404) return asset;
    }
    return toOrigin(request, env);
  },
} satisfies ExportedHandler<Env>;

// The Worker runs on a route of the site's own zone, so fetching the incoming request
// continues to the origin behind the proxied DNS record, with the visitor's Host and
// CF-Connecting-IP. Do not fetch *.onrender.com from here instead: that changes the
// Host (logins and comments then fail the origin check with 403) and, being another
// Cloudflare zone, replaces CF-Connecting-IP with one address shared by all visitors.
function toOrigin(request: Request, env: Env): Promise<Response> {
  if (!env.ORIGIN_SECRET) return fetch(request);
  const forwarded = new Request(request);
  forwarded.headers.set("X-Origin-Verify", env.ORIGIN_SECRET);
  return fetch(forwarded);
}
