// Serves pre-rendered public pages from Workers Static Assets and sends everything else
// (signed-in visitors, queries, writes, pages that were not exported) to the origin.

export interface Env {
  ASSETS: Fetcher;
  ORIGIN: string;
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
    return toOrigin(request, env, url);
  },
} satisfies ExportedHandler<Env>;

async function toOrigin(request: Request, env: Env, url: URL): Promise<Response> {
  const target = new URL(url.pathname + url.search, env.ORIGIN);
  const forwarded = new Request(target, new Request(request, { redirect: "manual" }));
  if (env.ORIGIN_SECRET) forwarded.headers.set("X-Origin-Verify", env.ORIGIN_SECRET);
  return fetch(forwarded);
}
