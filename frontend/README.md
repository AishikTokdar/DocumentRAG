# Deploy the DocumentRAG frontend

Set `VITE_API_BASE_URL` to the public backend origin for production and preview builds, for example `https://YOUR-SPACE.hf.space`. Use the origin without a path. Set the backend’s `CORS_ORIGINS` to the exact frontend origin and keep API keys in backend secrets.

| Platform | Root directory | Build command | Output directory |
| --- | --- | --- | --- |
| Cloudflare Pages (Git) | `frontend` | `npm run build` | `dist` |
| Vercel | Repository root or `frontend` | `npm run build` | `dist` |

Use Node.js 24. For Cloudflare Pages, set `NODE_VERSION=24` in the build environment. Vercel's rewrites and Cloudflare Pages' built-in SPA fallback handle direct navigation to routes such as `/chat` and `/api-status`.

## Cloudflare Pages Direct Upload

Set `VITE_API_BASE_URL` in `frontend/.env.local`, then run these commands from the repository root.

```sh
npm ci
npm --prefix frontend run build
```

Upload `frontend/dist`. Changing the API origin requires a new build and upload. Once deployed, open `/api-status` and try a PDF upload and a cited answer from `/chat`.
