# ai-poc-img-frontend -- React / Vite UI served by nginx (E2.0 AKS).
#
# Static files only: nginx serves the built UI and proxies /api/* to the Review UI API, an
# internal AKS service (BACKEND_URL, filled into the nginx config when the container starts).
# No backend code in this repo.
FROM node:22-alpine AS build

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY index.html tsconfig.json vite.config.ts ./
COPY public ./public
COPY app ./app

RUN npm run build

# nginx-unprivileged: the same nginx, built to run as a non-root user (uid 101), so the pod can
# use runAsNonRoot. It keeps its pid and temp files in /tmp.
FROM nginxinc/nginx-unprivileged:1.27-alpine

# 2026-12-30 (Trivy, DevOps review): the base's Alpine packages to their fixed versions -- busybox,
# busybox-binsh and ssl_client 1.38.0-r9 -> r12 (CVE-2026-124747). apk needs root; the image drops back to 101 below.
USER root
RUN apk upgrade --no-cache

# BACKEND_URL (required, from the environment: .env.development) is the Review UI API's URL;
# nginx fills it into this template when the container starts.
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html

USER 101:101

EXPOSE 3001

# Liveness / readiness: GET /healthz (200 from nginx itself, no backend call).
# The nginx config is written from the template at start into /etc/nginx/conf.d: with
# readOnlyRootFilesystem, mount emptyDirs at /etc/nginx/conf.d and /tmp.
CMD ["nginx", "-g", "daemon off;"]
