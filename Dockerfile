FROM node:26-alpine AS build
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM python:3.15-alpine
RUN apk add --no-cache tzdata
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    FDB_DASHBOARD_STATIC=/app/static \
    FDB_DASHBOARD_HOST=0.0.0.0 \
    FDB_DASHBOARD_PORT=8081
WORKDIR /app
COPY pyproject.toml LICENSE THIRD_PARTY_LICENSE README.md ./
COPY fdb_dashboard ./fdb_dashboard
RUN pip install --no-cache-dir . \
    && rm -rf /app/fdb_dashboard /app/build \
    && mkdir -p /data && chown 1000:1000 /data
COPY --from=build /build/dist ./static
# The release tag, such as v1.2.0-rc.2. Empty shows the package version.
ARG FDB_DASHBOARD_VERSION=
ENV FDB_DASHBOARD_VERSION=$FDB_DASHBOARD_VERSION
USER 1000:1000
EXPOSE 8081
ENTRYPOINT ["fdb-dashboard"]
CMD ["serve"]
