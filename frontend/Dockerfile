# The Daily Archive - web (React build served by nginx, /api proxied to the backend).
# Build context: the PROJECT ROOT (see docker-compose.yml), so deploy/nginx.conf is reachable.
FROM node:22-alpine AS build
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# VITE_API_URL is intentionally NOT set: the bundle calls the relative path /api (same origin).
RUN npm run build

FROM nginx:1.27-alpine
COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /src/dist /usr/share/nginx/html
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD wget -qO- http://127.0.0.1/healthz >/dev/null || exit 1
