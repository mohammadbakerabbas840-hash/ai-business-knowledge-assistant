FROM node:24-slim
WORKDIR /app
COPY package.json package-lock.json ./
ARG NPM_OFFLINE=false
RUN --mount=type=cache,id=knowledge-frontend-npm,target=/root/.npm,sharing=locked \
    npm ci --cache /root/.npm --no-audit --no-fund --offline="$NPM_OFFLINE" --prefer-offline \
    && node -e 'require("@next/swc-linux-" + process.arch + "-gnu"); require("sharp")'
COPY . .
ARG RELEASE_REVISION
ENV RELEASE_REVISION=$RELEASE_REVISION
ENV LARAVEL_URL=http://api:8000 NEXT_TELEMETRY_DISABLED=1
RUN npm run build
CMD ["node", "node_modules/next/dist/bin/next", "start", "--hostname", "0.0.0.0"]
