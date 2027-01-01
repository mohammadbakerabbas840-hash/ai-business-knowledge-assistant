<?php

namespace App\Http\Controllers;

use App\Models\Conversation;
use App\Models\Document;
use App\Models\Organization;
use App\Services\AiService;
use App\Services\Workspace;
use App\Services\WorkspaceNotifications;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Http\Response;
use Illuminate\Support\Facades\DB;

class ConversationShareController extends Controller
{
    public function __construct(private readonly WorkspaceNotifications $notifications) {}

    public function index(Request $request): JsonResponse
    {
        $workspace = Workspace::from($request);
        $data = $request->validate(['q' => ['nullable', 'string', 'max:100']]);
        $shares = $workspace->sharedConversations()
            ->whereRaw("LOWER(conversation_shares.title) LIKE ? ESCAPE '!'", [Workspace::literalSearch($data['q'] ?? '')])
            ->latest('conversation_shares.created_at')
            ->orderByDesc('conversations.id')->paginate(20, ['conversations.id', 'conversation_shares.title']);

        return response()->json($shares)->header('Cache-Control', 'private, no-store');
    }

    public function outgoing(Request $request): JsonResponse
    {
        $workspace = Workspace::from($request);
        abort_if($workspace->organizationId === null, 404);
        $threads = $workspace->conversations()->whereExists(DB::table('conversation_shares')->selectRaw('1')
            ->whereColumn('conversation_id', 'conversations.id'))->latest('id')->paginate(20, ['id', 'title']);

        return response()->json($threads)->header('Cache-Control', 'private, no-store');
    }

    public function show(Request $request, int $conversation, AiService $ai): JsonResponse
    {
        $workspace = Workspace::from($request);
        $result = DB::transaction(function () use ($workspace, $conversation) {
            $this->lockOrganization($workspace);
            $thread = Conversation::where('organization_id', $workspace->organizationId)->lockForUpdate()->findOrFail($conversation);
            $ids = $workspace->lockConversationSources($thread);
            $share = $workspace->sharedConversations()->where('conversations.id', $thread->id)
                ->firstOrFail(['conversation_shares.through_message_id', 'conversation_shares.title']);

            $messages = $thread->messages()->where('id', '<=', $share->through_message_id)
                ->get(['id', 'role', 'content', 'sources', 'model', 'context_document_ids']);
            abort_unless($workspace->hasTrackedEvidence($messages, $ids), 404);

            return [
                'id' => $thread->id,
                'title' => $share->title,
                'messages' => $messages,
            ];
        }, attempts: 3);

        if (Document::requiresScreening()) {
            $ids = DB::table('conversation_documents')->where('conversation_id', $conversation)->pluck('document_id')->all();
            $ai->verifyScreenedIndex($workspace, $ids);
            abort_unless($workspace->sharedConversations()->where('conversations.id', $conversation)->exists(), 404);
        }

        return response()->json($result)->header('Cache-Control', 'private, no-store');
    }

    public function recipients(Request $request, int $conversation): JsonResponse
    {
        $workspace = Workspace::from($request);
        $thread = $this->ownedThread($workspace, $conversation);
        $data = $request->validate(['q' => ['nullable', 'string', 'max:100']]);
        $pattern = Workspace::literalSearch($data['q'] ?? '');
        $shares = DB::table('organization_members')->join('users', 'users.id', '=', 'organization_members.user_id')
            ->leftJoin('conversation_shares', function ($join) use ($thread) {
                $join->on('conversation_shares.user_id', '=', 'users.id')->where('conversation_shares.conversation_id', $thread->id);
            })->where('organization_members.organization_id', $workspace->organizationId)
            ->where('users.id', '<>', $workspace->userId)
            ->whereRaw("LOWER(users.name) LIKE ? ESCAPE '!'", [$pattern])
            ->orderBy('users.name')->orderBy('users.id')
            ->paginate(20, ['users.id', 'users.name', 'conversation_shares.created_at as shared_at']);

        return response()->json($shares)->header('Cache-Control', 'private, no-store');
    }

    public function grant(Request $request, int $conversation, int $member): Response
    {
        $workspace = Workspace::from($request);
        $refresh = $request->validate(['refresh' => ['sometimes', 'boolean']])['refresh'] ?? false;
        abort_if($member === $workspace->userId, 422);
        DB::transaction(function () use ($workspace, $conversation, $member, $refresh) {
            $this->lockOrganization($workspace);
            $thread = $this->ownedThread($workspace, $conversation, lock: true);
            $ids = $workspace->lockConversationSources($thread);
            $recipient = new Workspace($member, $workspace->organizationId);
            $recipient->authorize(lock: true);
            abort_unless($recipient->documents()->screened()->where('status', 'ready')->whereIn('id', $ids)->count() === $ids->count(),
                422, __('The member needs access to every source document.'));
            $last = $thread->messages()->reorder()->max('id');
            abort_if($last === null, 422, __('This conversation has no messages to share.'));
            abort_unless($workspace->hasTrackedEvidence($thread->messages()->get(['id', 'sources', 'context_document_ids']), $ids), 404);
            $inserted = DB::table('conversation_shares')->insertOrIgnore([
                'conversation_id' => $thread->id, 'user_id' => $member,
                'through_message_id' => $last, 'title' => $thread->title, 'created_at' => now(),
            ]);
            if ($inserted) {
                $this->recordEvent($thread, $member, 'granted');
            } elseif ($refresh) {
                $changed = DB::table('conversation_shares')->where(['conversation_id' => $thread->id, 'user_id' => $member])
                    ->where(fn ($query) => $query->where('through_message_id', '<>', $last)->orWhere('title', '<>', $thread->title))
                    ->update(['through_message_id' => $last, 'title' => $thread->title]);
                if ($changed) {
                    $this->recordEvent($thread, $member, 'updated');
                }
            }
        }, attempts: 3);

        return response()->noContent();
    }

    public function revoke(Request $request, int $conversation, int $member): Response
    {
        $workspace = Workspace::from($request);
        DB::transaction(function () use ($workspace, $conversation, $member) {
            $this->lockOrganization($workspace);
            $thread = Conversation::where('organization_id', $workspace->organizationId)
                ->where('user_id', $workspace->userId)->lockForUpdate()->findOrFail($conversation);
            $removed = DB::table('conversation_shares')->where(['conversation_id' => $thread->id, 'user_id' => $member])->delete();
            if ($removed) {
                $this->recordEvent($thread, $member, 'revoked');
            }
        }, attempts: 3);

        return response()->noContent();
    }

    public function history(Request $request, int $conversation): JsonResponse
    {
        $workspace = Workspace::from($request);
        $thread = $this->ownedThread($workspace, $conversation);
        $events = DB::table('conversation_share_events')->where('conversation_id', $thread->id)
            ->latest('id')->paginate(20, ['id', 'recipient_id', 'action', 'created_at']);

        return response()->json($events)->header('Cache-Control', 'private, no-store');
    }

    private function recordEvent(Conversation $thread, int $member, string $action): void
    {
        $event = DB::table('conversation_share_events')->insertGetId([
            'conversation_id' => $thread->id, 'recipient_id' => $member,
            'action' => $action, 'created_at' => now(),
        ]);
        $this->notifications->record($thread->organization_id, $member, 'share_'.$action, 'share:'.$event, conversation: $thread->id);
    }

    private function ownedThread(Workspace $workspace, int $conversation, bool $lock = false): Conversation
    {
        abort_if($workspace->organizationId === null, 404);
        $query = $workspace->conversations()->where('tracks_access', true);

        return ($lock ? $query->lockForUpdate() : $query)->findOrFail($conversation);
    }

    private function lockOrganization(Workspace $workspace): void
    {
        abort_if($workspace->organizationId === null, 404);
        Organization::query()->lockForUpdate()->findOrFail($workspace->organizationId);
        $workspace->authorize(lock: true);
    }
}
