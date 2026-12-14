import { backendOrigin, protocol, revision } from '../../../release-settings.mjs';

export const dynamic = 'force-dynamic';

export async function GET() {
  const services = { next: { revision: revision(process.env.BUILD_RELEASE), protocol } };
  let status = 'unavailable';
  try {
    const upstream = await fetch(backendOrigin() + '/api/release', {
      signal: AbortSignal.timeout(5500), cache: 'no-store', redirect: 'error',
    });
    const payload = await upstream.json();
    for (const name of ['laravel', 'fastapi']) {
      const service = payload?.services?.[name];
      if (typeof service?.protocol === 'string' && /^[1-9][0-9]{0,3}$/.test(service.protocol)) {
        services[name] = { revision: revision(service.revision), protocol: service.protocol };
      }
    }
    if (Object.values(services).some(service => service.protocol !== protocol)) {
      status = 'incompatible';
    } else if (upstream.ok && payload.status === 'compatible' && services.laravel && services.fastapi) {
      status = 'compatible';
    }
  } catch {
    // Expose neither transport errors nor the upstream response body.
  }
  return Response.json({ status, services }, {
    status: status === 'compatible' ? 200 : 503, headers: { 'Cache-Control': 'no-store' },
  });
}
