import assert from 'node:assert/strict';
import test from 'node:test';
import { backendOrigin, revision } from './release-settings.mjs';
import { GET } from './app/api/release/route.js';

test('service origins and revision identifiers are constrained', () => {
  assert.equal(backendOrigin('https://api.example.test/'), 'https://api.example.test');
  for (const bad of ['https:api.example.test', 'https://api.example.test/api', 'https://secret@api.example.test', 'http://api.example.test?']) {
    assert.throws(() => backendOrigin(bad));
  }
  assert.equal(revision('synthetic-key'), 'unidentified');
});

test('frontend detects protocol incompatibility without forwarding upstream details', async t => {
  const laravel = { protocol: '1', revision: 'aabbccd' };
  const fastapi = { protocol: '2', revision: 'synthetic-secret', token: 'synthetic-secret' };
  const mock = t.mock.method(globalThis, 'fetch', async () => Response.json({
    status: 'incompatible', services: { laravel, fastapi }, token: 'synthetic-secret',
  }, { status: 503 }));
  const response = await GET();
  assert.equal(response.status, 503);
  assert.equal(response.headers.get('cache-control'), 'no-store');
  assert.deepEqual((await response.json()).services.fastapi, { protocol: '2', revision: 'unidentified' });
  assert.equal(mock.mock.calls[0].arguments[1].redirect, 'error');
  mock.mock.mockImplementation(async () => Response.json({
    status: 'compatible', services: { laravel, fastapi: { protocol: '1', revision: 'aabbccd' } },
  }));
  assert.equal((await GET()).status, 200);
});
