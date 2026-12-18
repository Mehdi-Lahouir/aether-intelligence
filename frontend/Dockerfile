FROM node:22-alpine AS deps
WORKDIR /app
COPY package*.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
FROM deps AS build
COPY tsconfig.json bundle.mjs ./
COPY src src
RUN npm run build
FROM node:22-alpine AS web
WORKDIR /app
COPY --from=build /app/dist dist
COPY server.mjs ./
USER node
CMD ["node","server.mjs"]
