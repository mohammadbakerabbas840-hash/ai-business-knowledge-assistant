<?php

namespace App\Services;

use App\Models\Document;
use Illuminate\Support\Facades\DB;
use LogicException;

class WorkspaceNotifications
{
    public function record(string $organization, int $recipient, string $action, string $key, ?int $document = null,
        ?int $conversation = null, ?int $discussionEvent = null, ?int $invitation = null, bool $accountScope = false): void
    {
        if (DB::transactionLevel() === 0) {
            throw new LogicException('Workspace activity requires an active business transaction.');
        }
        if (! $accountScope && ! DB::table('organization_members')
            ->where('organization_id', $organization)->where('user_id', $recipient)->exists()) {
            return;
        }
        $enabled = DB::table('review_notification_preferences')->where('organization_id', $organization)
            ->where('user_id', $recipient)->value('activity_enabled');
        if (! ($enabled ?? true)) {
            return;
        }
        DB::table('review_notifications')->upsert([
            'organization_id' => $organization, 'user_id' => $recipient,
            'activity_action' => $action, 'activity_key' => $key, 'created_at' => now(),
            'activity_document_id' => $document, 'activity_conversation_id' => $conversation,
            'discussion_event_id' => $discussionEvent, 'invitation_id' => $invitation, 'account_scope' => $accountScope,
        ], ['organization_id', 'user_id', 'activity_key'], ['activity_key']);
    }

    public function document(Document $document, string $action): void
    {
        if ($document->organization_id !== null) {
            $this->record($document->organization_id, $document->user_id, $action,
                "document:{$document->id}:{$document->index_generation}:$action", document: $document->id);
        }
    }
}
