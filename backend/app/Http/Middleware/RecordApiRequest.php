<?php

namespace App\Http\Middleware;

use Closure;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Log;
use Illuminate\Support\Str;
use Symfony\Component\HttpFoundation\Response;

class RecordApiRequest
{
    /**
     * Handle an incoming request.
     *
     * @param  Closure(Request): (Response)  $next
     */
    public function handle(Request $request, Closure $next): Response
    {
        if (! $request->is('api/*')) {
            return $next($request);
        }
        $id = (string) Str::uuid();
        $request->attributes->set('request_id', $id);
        $start = hrtime(true);
        $response = $next($request);
        $response->headers->set('X-Request-Id', $id);
        $response->headers->addCacheControlDirective('private');
        $response->headers->addCacheControlDirective('no-store');
        Log::info('knowledge.api_request', [
            'request_id' => $id, 'method' => $request->method(), 'route' => $request->route()?->uri(),
            'status' => $response->getStatusCode(), 'latency_ms' => (int) ((hrtime(true) - $start) / 1_000_000),
        ]);

        return $response;
    }
}
