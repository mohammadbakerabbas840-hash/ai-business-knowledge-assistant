export const protocol = '1';

export function revision(value) {
  return typeof value === 'string' && /^[0-9a-f]{7,40}$/.test(value) ? value : 'unidentified';
}

export function backendOrigin(value = process.env.LARAVEL_URL || 'http://127.0.0.1:8000') {
  const url = URL.parse(value);
  if (!url || !/^https?:\/\//i.test(value) || value.includes('@') || url.username || url.password ||
      url.pathname !== '/' || value.includes('?') || value.includes('#') || /[\s\\]/.test(value)) {
    throw new Error('LARAVEL_URL must be an HTTP or HTTPS origin.');
  }
  return url.origin;
}
