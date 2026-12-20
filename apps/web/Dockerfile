# Website image (landing, checker, guides, upload page, review console). Build from the repo root:
#   docker build -f apps/web/Dockerfile --build-arg NEXT_PUBLIC_ENGINE_URL=https://example.org .
FROM node:22-slim AS build
ENV NEXT_TELEMETRY_DISABLED=1 CI=1
RUN corepack enable
WORKDIR /app
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY apps/web ./apps/web
# the landing page shows the measured results, read from here at build time
COPY eval/results ./eval/results
RUN pnpm install --frozen-lockfile --filter web
# The engine's address is built into the page (the page may connect only there).
ARG NEXT_PUBLIC_ENGINE_URL=http://localhost:8000
ENV NEXT_PUBLIC_ENGINE_URL=$NEXT_PUBLIC_ENGINE_URL
RUN pnpm --filter web build

FROM node:22-slim
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000
WORKDIR /app
COPY --from=build --chown=node /app /app
USER node
WORKDIR /app/apps/web
EXPOSE 3000
CMD ["node", "node_modules/next/dist/bin/next", "start", "-p", "3000"]
