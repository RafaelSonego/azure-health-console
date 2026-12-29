FROM node:24-alpine
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --omit=dev --no-audit --no-fund
COPY server.js load.js ./
ARG APP_VERSION=1.0
ARG CPU_MS=100
ENV APP_VERSION=$APP_VERSION CPU_MS=$CPU_MS NODE_ENV=production
USER node
# The New Relic agent loads only when there is a license key; server.js itself knows nothing about it.
CMD ["sh", "-c", "[ -z \"$NEW_RELIC_LICENSE_KEY\" ] || export NODE_OPTIONS='-r newrelic'; exec node server.js"]
