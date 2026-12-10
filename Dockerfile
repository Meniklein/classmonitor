# Production-образ фронтенда: сборка Vite -> статика в nginx,
# /api проксируется на backend внутри Docker-сети (см. deploy/nginx.conf).
FROM node:22-alpine AS build

WORKDIR /app

COPY package.json package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci

COPY index.html vite.config.js ./
COPY public ./public
COPY src ./src
# Адрес отдельного демо-стенда для кнопок «Попробовать демо» в hero.
# Локально фронтенд сам подставит http://127.0.0.1:8081, в production задайте
# --build-arg VITE_DEMO_URL=https://demo.<ваш-домен> (см. README).
ARG VITE_DEMO_URL=
ENV VITE_DEMO_URL=$VITE_DEMO_URL
RUN npm run build

FROM nginx:1.27-alpine

COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80
HEALTHCHECK --interval=10s --timeout=3s --retries=6 \
  CMD wget -q -O /dev/null http://127.0.0.1/ || exit 1
