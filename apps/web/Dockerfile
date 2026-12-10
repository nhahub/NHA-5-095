FROM debian:bookworm-slim AS build

ARG FLUTTER_VERSION=3.41.9
ARG API_BASE_URL=""
ENV PATH="/opt/flutter/bin:${PATH}" CI=true
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl git unzip xz-utils \
    && rm -rf /var/lib/apt/lists/* \
    && git clone --depth 1 --branch "${FLUTTER_VERSION}" https://github.com/flutter/flutter.git /opt/flutter \
    && flutter precache --web

WORKDIR /app
COPY apps/web/Frontend/pubspec.yaml apps/web/Frontend/pubspec.lock ./
RUN flutter pub get
COPY apps/web/Frontend/lib ./lib
COPY apps/web/Frontend/assets ./assets
COPY apps/web/Frontend/web ./web
RUN flutter build web --release --no-pub --dart-define="API_BASE_URL=${API_BASE_URL}"

FROM nginx:alpine
COPY apps/web/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/build/web /usr/share/nginx/html
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD wget -qO- http://127.0.0.1/health || exit 1
