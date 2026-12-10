import { fileURLToPath } from 'node:url';

export default {
  distDir: process.env.NEXT_BUILD_DIR || '.next',
  turbopack: { root: fileURLToPath(new URL('.', import.meta.url)) },
  experimental: { proxyTimeout: 180_000, proxyClientMaxBodySize: '12mb' },
  async rewrites() {
    return [{ source: '/api/:path*', destination: (process.env.LARAVEL_URL || 'http://127.0.0.1:8000') + '/api/:path*' }];
  },
};
