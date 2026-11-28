function trimTrailingSlashes(s: string): string {
  return s.replace(/\/+$/, "");
}

export function resolveApiBaseUrl(): string {
  const raw = import.meta.env.VITE_API_BASE_URL;
  const trimmed = typeof raw === "string" ? raw.trim() : "";

  if (trimmed) {
    if (trimmed.startsWith("/")) {
      const rel = trimTrailingSlashes(trimmed) || "/";
      return rel === "/" ? "" : rel;
    } else {
      return trimTrailingSlashes(trimmed);
    }
  }

  if (!import.meta.env.DEV) return "";

  const envProxyTarget = import.meta.env.VITE_DEV_PROXY_TARGET;
  if (typeof envProxyTarget === "string" && envProxyTarget.trim()) {
    return trimTrailingSlashes(envProxyTarget.trim());
  }

  const envPort =
    import.meta.env.VITE_BACKEND_PORT || import.meta.env.VITE_PORT;
  if (envPort && String(envPort).trim()) {
    const host =
      typeof window !== "undefined" && window.location.hostname
        ? window.location.hostname
        : "localhost";
    return `http://${host}:${String(envPort).trim()}`;
  }

  const defaultHost =
    typeof window !== "undefined" && window.location.hostname
      ? window.location.hostname
      : "localhost";
  return `http://${defaultHost}:8000`;
}

export function resolveSentryTunnelUrl(apiBaseUrl: string = resolveApiBaseUrl()): string {
  const base = trimTrailingSlashes(apiBaseUrl);
  if (base.startsWith("http://") || base.startsWith("https://")) {
    return `${base}/api/oversight`;
  }
  if (base.startsWith("/")) {
    return `${base}/oversight`;
  }
  return `${base}/api/oversight`;
}

export const API_BASE_URL = resolveApiBaseUrl();
export const SENTRY_TUNNEL_URL = resolveSentryTunnelUrl(API_BASE_URL);

export function joinApiUrl(path: string): string {
  const p = path.startsWith("/") ? path : `/${path}`;
  const currentBase = trimTrailingSlashes(resolveApiBaseUrl());
  if (!currentBase || currentBase === "/") {
    return p;
  }
  return `${currentBase}${p}`;
}
