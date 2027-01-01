<?php

namespace App\Jobs;

use App\Models\Document;
use App\Services\AiService;
use Illuminate\Contracts\Queue\ShouldBeUnique;
use Illuminate\Contracts\Queue\ShouldQueue;
use Illuminate\Foundation\Queue\Queueable;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\Log;
use Throwable;

class ReconcileScreeningRevocations implements ShouldBeUnique, ShouldQueue
{
    use Queueable;

    public const LOCK = 'screening:reconcile:running';

    public int $uniqueFor = 1800;

    public int $timeout = 120;

    public int $tries = 3;

    public array $backoff = [30, 90];

    public function handle(AiService $ai): void
    {
        $this->reconcile($ai);
    }

    public function reconcile(AiService $ai): array|false
    {
        // Share the execution lease with manual sweeps and redelivered jobs.
        return Cache::lock(self::LOCK, 150)->get(function () use ($ai) {
            $pending = Document::where('screening_state', 'infected')->where('screening_revocation_pending', true);
            // Rotate past persistent failures. The database flag, never this hint, determines eligibility.
            $cursor = (int) Cache::get('screening:reconcile:cursor', 0);
            $first = (clone $pending)->orderBy('id')->limit(11)->pluck('id');
            $ids = $first->take(10);
            if ($first->count() > 10 && $cursor > 0) {
                $next = (clone $pending)->where('id', '>', $cursor)->orderBy('id')->limit(10)->pluck('id');
                if ($next->isNotEmpty()) {
                    $ids = $next;
                }
            }
            $confirmed = $failed = 0;
            foreach ($ids as $id) {
                $document = (clone $pending)->find($id);
                if ($document === null) {
                    continue;
                }
                try {
                    if ($ai->revokeScreening($document)) {
                        $confirmed++;
                    } else {
                        $failed++;
                    }
                } catch (Throwable) {
                    $failed++;
                }
            }
            Cache::put('screening:reconcile:cursor', $ids->last() ?? 0, 3600);
            if ($failed > 0) {
                Log::warning('knowledge.screening_reconciliation_incomplete', ['failed' => $failed]);
            }

            return [$confirmed, $failed];
        });
    }
}
