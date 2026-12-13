// Serves pre-rendered public pages from Workers Static Assets and sends everything else
// (signed-in visitors, queries, writes, pages that were not exported) to the origin.
//
// /static/* (CSS, JS, images) never reaches this code: wrangler.jsonc excludes it from
// run_worker_first, so Cloudflare serves those files directly, free and without limit,
// with the headers in dist/_headers. Only page requests count against the free plan's
// 100,000 Worker requests a day.

export interface Env {
  ASSETS: Fetcher;
  ORIGIN_SECRET?: string;
  // Optional: an https address on the origin (for example its /health/live on
  // onrender.com) that the cron trigger opens so the free Render service stays awake.
  KEEP_WARM_URL?: string;
}

// Session cookies of the application (app/auth.py): their owners see personal pages.
const SESSION_COOKIE = /(?:^|;\s*)(?:tdv_session|tdv_user_session)=/;

// The app adds these to every response (app/main.py). A page served from ASSETS by this
// code does not pass through the app, and may not get the rules in dist/_headers either.
const SECURITY_HEADERS: Record<string, string> = {
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
  "Referrer-Policy": "strict-origin-when-cross-origin",
  "Content-Security-Policy": "base-uri 'self'; object-src 'none'; frame-ancestors 'none'; form-action 'self'",
  "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
};

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);
    const readOnly = request.method === "GET" || request.method === "HEAD";
    const personal = SESSION_COOKIE.test(request.headers.get("cookie") ?? "");

    if (readOnly && !personal && url.search === "") {
      const asset = await env.ASSETS.fetch(request);
      if (asset.status !== 404) return withSecurityHeaders(asset);
    }
    return toOrigin(request, env);
  },

  async scheduled(_controller: ScheduledController, env: Env, ctx: ExecutionContext): Promise<void> {
    const target = env.KEEP_WARM_URL ?? "";
    if (!target.startsWith("https://")) return; // keep-warm is off unless the owner sets it
    ctx.waitUntil(fetch(target, { headers: { "User-Agent": "truyen-edge keep-warm" } }).then(() => undefined, () => undefined));
  },
} satisfies ExportedHandler<Env>;

function withSecurityHeaders(response: Response): Response {
  const copy = new Response(response.body, response);
  for (const [name, value] of Object.entries(SECURITY_HEADERS)) {
    if (!copy.headers.has(name)) copy.headers.set(name, value);
  }
  return copy;
}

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
