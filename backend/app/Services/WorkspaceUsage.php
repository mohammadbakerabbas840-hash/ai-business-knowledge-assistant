<?php

namespace App\Services;

use Illuminate\Support\Facades\DB;

class WorkspaceUsage
{
    public function reserve(Workspace $workspace): void
    {
        $limit = $workspace->organizationId === null ? null : DB::table('organizations')
            ->where('id', $workspace->organizationId)->value('daily_chat_limit');
        $limit ??= (int) config('ai.daily_chat_limit');
        $key = ['workspace_key' => $workspace->indexOwner(), 'day' => now()->toDateString()];
        DB::transaction(function () use ($key, $limit, $workspace) {
            $workspace->authorize(lock: true);
            DB::table('workspace_daily_requests')->insertOrIgnore($key + ['requests' => 0]);
            $counter = DB::table('workspace_daily_requests')->where($key);
            if ($limit > 0) {
                $counter->where('requests', '<', $limit);
            }
            abort_unless($counter->increment('requests') === 1, 429, 'This workspace reached its daily chat limit.');
        }, attempts: 3);
    }

    public function record(Workspace $workspace, int $latency, ?array $answer): void
    {
        $model = $answer['model'] ?? null;
        $routing = $answer['routing'] ?? [];
        $usage = (array) ($answer['usage'] ?? []);
        $local = in_array($model, ['local-router', 'local-excerpts'], true);
        $configured = config('ai.generation_rates');
        $rates = is_array($configured) ? ($configured[$model ?? ''] ?? $configured[$answer['configured_model'] ?? ''] ?? []) : [];
        $cost = $local ? 0 : null;
        if (is_array($rates) && isset($usage['prompt_tokens'], $usage['completion_tokens'], $rates['input'], $rates['output'])
            && is_int($rates['input']) && is_int($rates['output'])
            && min($rates['input'], $rates['output']) >= 0 && max($rates['input'], $rates['output']) <= 1_000_000_000
            && max($usage['prompt_tokens'], $usage['completion_tokens']) <= 1_000_000) {
            // Rates are integer micro-USD per million tokens.
            $microUnits = $usage['prompt_tokens'] * $rates['input'] + $usage['completion_tokens'] * $rates['output'];
            $cost = intdiv($microUnits + 500_000, 1_000_000);
        }
        DB::table('workspace_usage_events')->insert([
            'workspace_key' => $workspace->indexOwner(),
            'user_id' => $workspace->userId,
            'model' => $model,
            'intent' => $routing['intent'] ?? null,
            'outcome' => $answer === null ? 'failed' : ($routing['outcome'] ?? 'answered'),
            'latency_ms' => $latency,
            'generation_tokens' => $local ? 0 : ($usage['total_tokens'] ?? null),
            'estimated_generation_cost_microusd' => $cost,
            'created_at' => now(),
        ]);
    }
}
