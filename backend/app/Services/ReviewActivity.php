<?php

namespace App\Services;

use App\Models\WorkspaceReview;
use Illuminate\Support\Facades\DB;

class ReviewActivity
{
    public const NOTIFICATION_RETENTION_DAYS = 90;

    public function record(WorkspaceReview $review, ?int $actor, string $action, ?int $reviewer = null, ?string $text = null, mixed $deadline = null): void
    {
        $event = DB::table('workspace_review_events')->insertGetId([
            'workspace_review_id' => $review->id, 'actor_id' => $actor, 'reviewer_id' => $reviewer,
            'action' => $action, 'explanation' => $text, 'deadline' => $deadline, 'created_at' => now(),
        ]);
        if (in_array($action, ['requested', 'reviewer_removed'], true)) {
            return;
        }
        $assignments = DB::table('workspace_reviewers')->where('workspace_review_id', $review->id);
        if ($action === 'overdue') {
            $assignments->whereIn('state', ['pending', 'in_progress']);
        }
        $recipients = $action === 'assigned' ? collect([$reviewer]) : $assignments->pluck('user_id')->push($review->requester_id);
        $disabled = DB::table('review_notification_preferences')->where('organization_id', $review->organization_id)
            ->whereIn('user_id', $recipients)->where('enabled', false)->pluck('user_id');
        $rows = $recipients->diff($disabled)->reject(fn ($id) => (int) $id === $actor)->unique()
            ->map(fn ($id) => ['organization_id' => $review->organization_id, 'event_id' => $event,
                'user_id' => $id, 'created_at' => now()])->values()->all();
        if ($rows !== []) {
            DB::table('review_notifications')->upsert($rows, ['event_id', 'user_id'], ['event_id']);
        }
    }

    public function recordOverdue(): int
    {
        $cutoff = now();
        $ids = WorkspaceReview::whereIn('state', ['pending', 'in_progress'])->where('deadline', '<', $cutoff)
            ->whereNotExists(DB::table('workspace_review_events')->selectRaw('1')
                ->whereColumn('workspace_review_id', 'workspace_reviews.id')->where('action', 'overdue')
                ->whereColumn('workspace_review_events.deadline', 'workspace_reviews.deadline'))
            ->orderBy('deadline')->orderBy('id')->limit(200)->pluck('id');
        $created = 0;
        foreach ($ids as $id) {
            $created += DB::transaction(function () use ($id, $cutoff) {
                $review = WorkspaceReview::lockForUpdate()->find($id);
                if (! $review || ! in_array($review->state, ['pending', 'in_progress'], true)
                    || $review->deadline === null || $review->deadline->gte($cutoff)
                    || DB::table('workspace_review_events')->where('workspace_review_id', $id)
                        ->where('action', 'overdue')->where('deadline', $review->deadline)->exists()) {
                    return 0;
                }
                $this->record($review, null, 'overdue', deadline: $review->deadline);

                return 1;
            }, attempts: 3);
        }

        return $created;
    }
}
