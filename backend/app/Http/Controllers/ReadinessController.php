<?php

namespace App\Http\Controllers;

use App\Services\AiService;
use App\Services\DocumentStorage;
use Illuminate\Http\JsonResponse;
use Illuminate\Support\Facades\DB;
use Throwable;

class ReadinessController extends Controller
{
    public function __invoke(AiService $ai, DocumentStorage $storage): JsonResponse
    {
        try {
            DB::select('SELECT 1');
            $ready = $storage->ready() && $ai->isReady();
        } catch (Throwable) {
            $ready = false;
        }

        return response()->json(['status' => $ready ? 'ready' : 'unavailable'], $ready ? 200 : 503)
            ->header('Cache-Control', 'no-store');
    }
}
