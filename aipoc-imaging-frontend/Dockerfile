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
COPY src ./src

RUN npm run build

FROM nginx:1.27-alpine

# Set per environment (see .env.development): the Review UI API's in-cluster URL.
ENV BACKEND_URL=http://ai-poc-img-ui-api:3000
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 3001

# Liveness / readiness: GET / (the built index.html) answers 200 once nginx is up.
CMD ["nginx", "-g", "daemon off;"]
