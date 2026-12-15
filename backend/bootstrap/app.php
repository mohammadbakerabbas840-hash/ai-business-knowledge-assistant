<?php

use App\Http\Middleware\RecordApiRequest;
use App\Http\Middleware\SetInterfaceLocale;
use App\Services\DocumentStorageException;
use App\Services\ProviderQualification;
use Illuminate\Auth\AuthenticationException;
use Illuminate\Contracts\Debug\ShouldntReport;
use Illuminate\Database\QueryException;
use Illuminate\Foundation\Application;
use Illuminate\Foundation\Configuration\Exceptions;
use Illuminate\Foundation\Configuration\Middleware;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Log;
use Illuminate\Validation\ValidationException;
use Symfony\Component\HttpKernel\Exception\HttpExceptionInterface;

return Application::configure(basePath: dirname(__DIR__))
    ->withRouting(
        web: __DIR__.'/../routes/web.php',
        api: __DIR__.'/../routes/api.php',
        commands: __DIR__.'/../routes/console.php',
        health: '/up',
    )
    ->withMiddleware(function (Middleware $middleware): void {
        $middleware->redirectGuestsTo(
            fn (Request $request): ?string => $request->is('api/*') ? null : route('login'),
        );
        $middleware->append(RecordApiRequest::class);
        $middleware->api(prepend: SetInterfaceLocale::class);
        $middleware->api(append: ProviderQualification::class);
    })
    ->withExceptions(function (Exceptions $exceptions): void {
        $exceptions->report(function (Throwable $error): ?bool {
            if (! request()->is('api/*')) {
                return null;
            }

            Log::error('knowledge.api_failure', [
                'exception' => $error::class,
                'route' => request()->route()?->uri(),
                'request_id' => request()->attributes->get('request_id'),
            ]);

            return false;
        });
        $exceptions->render(function (Throwable $error, Request $request) {
            if ($request->is('api/readiness') && $error instanceof QueryException) {
                return response()->json(['status' => 'unavailable'], 503)->header('Cache-Control', 'no-store');
            }
            if ($request->is('api/*') && $error instanceof DocumentStorageException) {
                return response()->json(['message' => $error->getMessage(), 'code' => $error->reason], $error->getStatusCode())
                    ->header('Cache-Control', 'private, no-store');
            }
            $status = $error instanceof HttpExceptionInterface ? $error->getStatusCode() : 500;
            if ($request->is('api/*') && $status >= 500
                && ! $error instanceof ShouldntReport
                && ! $error instanceof ValidationException
                && ! $error instanceof AuthenticationException) {
                return response()->json(['message' => __('The request could not be completed.')], $status);
            }
        });
        $exceptions->shouldRenderJsonWhen(
            fn (Request $request) => $request->is('api/*') || $request->expectsJson(),
        );
    })->create();
