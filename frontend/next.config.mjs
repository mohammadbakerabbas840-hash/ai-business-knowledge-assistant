import { fileURLToPath } from 'node:url';
import { backendOrigin, revision } from './release-settings.mjs';

export default {
  distDir: process.env.NEXT_BUILD_DIR || '.next',
  turbopack: { root: fileURLToPath(new URL('.', import.meta.url)) },
  experimental: { proxyTimeout: 180_000, proxyClientMaxBodySize: '12mb' },
  env: { BUILD_RELEASE: revision(process.env.RELEASE_REVISION || process.env.VERCEL_GIT_COMMIT_SHA) },
  async rewrites() {
    return [{ source: '/api/:path*', destination: backendOrigin() + '/api/:path*' }];
  },
};
