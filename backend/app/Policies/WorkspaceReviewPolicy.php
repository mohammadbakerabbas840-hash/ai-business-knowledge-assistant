<?php

namespace App\Policies;

use App\Models\Conversation;
use App\Models\Document;
use App\Models\WorkspaceReview;
use App\Services\Workspace;
use Illuminate\Support\Facades\DB;

class WorkspaceReviewPolicy
{
    public function subject(Workspace $workspace, WorkspaceReview $review, bool $lock = false): Document|Conversation|null
    {
        if ($workspace->organizationId === null || $workspace->organizationId !== $review->organization_id) {
            return null;
        }
        if (! DB::table('organization_members')->where([
            'organization_id' => $workspace->organizationId, 'user_id' => $workspace->userId,
        ])->exists()) {
            return null;
        }
        if ($review->document_id !== null) {
            if ($lock) {
                Document::where('organization_id', $workspace->organizationId)->lockForUpdate()->find($review->document_id, ['id']);
            }

            return $workspace->documents()->where('status', 'ready')->where('index_generation', $review->subject_revision)
                ->find($review->document_id);
        }
        $query = Conversation::where('organization_id', $workspace->organizationId)->where('tracks_access', true);
        $thread = ($lock ? $query->lockForUpdate() : $query)->find($review->conversation_id);
        if ($thread === null || (int) $thread->messages()->reorder()->max('id') !== $review->subject_revision) {
            return null;
        }
        $sources = $lock ? $workspace->lockConversationSources($thread) : DB::table('conversation_documents')
            ->where('conversation_id', $thread->id)->pluck('document_id');
        if (! $workspace->canDiscussConversation($thread) || $workspace->documents()->where('status', 'ready')
            ->whereIn('id', $sources)->count() !== $sources->count()) {
            return null;
        }

        return $workspace->hasTrackedEvidence($thread->messages()->reorder()
            ->select(['id', 'sources', 'context_document_ids'])->cursor(), $sources) ? $thread : null;
    }
}
