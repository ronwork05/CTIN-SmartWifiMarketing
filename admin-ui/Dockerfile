FROM node:22-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

FROM node:22-alpine AS builder
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1 \
    TZ=Etc/UTC
COPY --from=deps /app/node_modules ./node_modules
COPY . .
RUN npm run build

FROM node:22-alpine AS runner
WORKDIR /app

ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    TZ=Etc/UTC \
    HOSTNAME=0.0.0.0 \
    PORT=3000

RUN addgroup --system --gid 1001 swm && adduser --system --uid 1001 --ingroup swm swm

COPY --from=builder --chown=swm:swm /app/public ./public
COPY --from=builder --chown=swm:swm /app/.next/standalone ./
COPY --from=builder --chown=swm:swm /app/.next/static ./.next/static

USER swm

EXPOSE 3000

CMD ["node", "server.js"]
