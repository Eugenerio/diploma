# syntax=docker/dockerfile:1.7
#
# Single-stage image used by `docker compose up` for local development.
# Production frontend is built and served by Vercel, so this image is not
# the one that ends up in the cloud — it only powers the one-command local
# dev workflow.

FROM node:20-alpine

WORKDIR /app

# Install dependencies first for layer caching. We intentionally use
# `npm install` rather than `npm ci` so that a fresh clone without
# package-lock.json still works.
COPY package.json package-lock.json* ./
RUN npm install --no-audit --no-fund

# Source is bind-mounted in docker-compose.yml so hot reload works.
COPY . .

ENV NODE_ENV=development
ENV NEXT_TELEMETRY_DISABLED=1

EXPOSE 3000

CMD ["npm", "run", "dev"]
