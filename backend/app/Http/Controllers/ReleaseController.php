<?php

namespace App\Http\Controllers;

use App\Services\AiService;
use Illuminate\Http\JsonResponse;
use Throwable;

class ReleaseController extends Controller
{
    public function __invoke(AiService $ai): JsonResponse
    {
        $services = [
            'laravel' => ['revision' => $this->revision(config('app.release_revision')), 'protocol' => AiService::PROTOCOL],
        ];
        $status = 'unavailable';
        try {
            $upstream = $ai->release();
            $protocol = $upstream['protocol'] ?? null;
            if (is_string($protocol) && preg_match('/\A[1-9][0-9]{0,3}\z/', $protocol)) {
                $services['fastapi'] = ['revision' => $this->revision($upstream['revision'] ?? null), 'protocol' => $protocol];
                $status = $protocol === AiService::PROTOCOL ? 'compatible' : 'incompatible';
            }
        } catch (Throwable) {
            // This public probe reports only a fixed failure state.
        }

        return response()->json(['status' => $status, 'services' => $services], $status === 'compatible' ? 200 : 503)
            ->header('Cache-Control', 'no-store');
    }

    private function revision(mixed $value): string
    {
        return is_string($value) && preg_match('/\A[0-9a-f]{7,40}\z/', $value) ? $value : 'unidentified';
    }
}
