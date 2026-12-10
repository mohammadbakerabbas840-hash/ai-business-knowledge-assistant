<?php

namespace App\Http\Controllers;

use App\Services\Workspace;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;

class AnalyticsController extends Controller
{
    public function index(Request $request): JsonResponse
    {
        $workspace = Workspace::from($request);
        $filters = $request->validate(['days' => ['sometimes', 'integer', 'in:7,30,90']]);
        $days = (int) ($filters['days'] ?? 30);
        $report = DB::transaction(function () use ($workspace, $days) {
            $workspace->authorize(write: true, lock: true);

            return $this->summarize($workspace, $days);
        });

        return response()->json($report)->header('Cache-Control', 'private, no-store');
    }

    private function summarize(Workspace $workspace, int $days): array
    {
        $start = now()->startOfDay()->subDays($days - 1);
        $events = DB::table('workspace_usage_events')->where('workspace_key', $workspace->indexOwner())->where('created_at', '>=', $start);
        $totals = (clone $events)->selectRaw('COUNT(*) AS requests, COUNT(DISTINCT user_id) AS active_users,
            AVG(latency_ms) AS average_latency_ms, SUM(generation_tokens) AS generation_tokens,
            SUM(estimated_generation_cost_microusd) AS cost, COUNT(estimated_generation_cost_microusd) AS cost_observations')->first();
        $count = (int) $totals->requests;
        $counts = fn (string $column) => (clone $events)->whereNotNull($column)
            ->selectRaw($column.', COUNT(*) AS requests')->groupBy($column)->orderByDesc('requests')->limit(30)->get();
        $conversations = DB::table('conversations')->where('organization_id', $workspace->organizationId);
        if ($workspace->organizationId === null) {
            $conversations->where('user_id', $workspace->userId);
        }

        return [
            'days' => $days, 'from' => $start->toDateString(),
            'requests' => $count, 'active_users' => (int) $totals->active_users,
            'average_latency_ms' => $count ? round((float) $totals->average_latency_ms, 1) : null,
            'p95_latency_ms' => $count ? (int) (clone $events)->orderBy('latency_ms')
                ->offset((int) ceil(.95 * $count) - 1)->limit(1)->value('latency_ms') : null,
            'generation_tokens' => $totals->generation_tokens === null ? null : (int) $totals->generation_tokens,
            'estimated_generation_cost_microusd' => $totals->cost === null ? null : (int) $totals->cost,
            'cost_observations' => (int) $totals->cost_observations,
            'documents' => $workspace->documents()->count(), 'failed_documents' => $workspace->documents()->where('status', 'failed')->count(),
            'conversations' => $conversations->count(),
            'daily' => (clone $events)->selectRaw('DATE(created_at) AS day, COUNT(*) AS requests')
                ->groupByRaw('DATE(created_at)')->orderBy('day')->get(),
            'models' => $counts('model'), 'intents' => $counts('intent'), 'outcomes' => $counts('outcome'),
            'feedback' => DB::table('answer_feedback')->where('workspace_key', $workspace->indexOwner())
                ->where('created_at', '>=', $start)->selectRaw('rating, COUNT(*) AS responses')
                ->groupBy('rating')->orderBy('rating')->get(),
        ];
    }
}
