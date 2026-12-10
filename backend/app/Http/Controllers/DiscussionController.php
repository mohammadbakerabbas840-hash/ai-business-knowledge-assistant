<?php

namespace App\Http\Controllers;

use App\Models\Conversation;
use App\Models\Document;
use App\Models\Organization;
use App\Services\Workspace;
use App\Services\WorkspaceNotifications;
use Closure;
use Illuminate\Database\Query\Builder;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Http\Response;
use Illuminate\Support\Facades\DB;

class DiscussionController extends Controller
{
    public function __construct(private readonly WorkspaceNotifications $notifications) {}

    public function index(Request $request, int $subject): JsonResponse
    {
        $data = $request->validate(['parent_id' => ['nullable', 'integer', 'min:1'], 'page' => ['sometimes', 'integer', 'min:1', 'max:10000']]);
        $result = $this->withSubject($request, $subject, function (Workspace $workspace, Builder $comments) use ($data) {
            $table = $comments->from;
            $parent = $data['parent_id'] ?? null;
            if ($parent !== null) {
                abort_unless((clone $comments)->whereNull('parent_id')->where('id', $parent)->exists(), 404);
            }
            $unresolved = $parent === null ? (clone $comments)->whereNull('parent_id')
                ->whereNull('resolved_at')->whereNull('deleted_at')->count() : null;
            $page = $comments->where('parent_id', $parent)->leftJoin('users', 'users.id', '=', $table.'.author_id')
                ->orderBy($table.'.id')->simplePaginate(20, [
                    $table.'.id', 'parent_id', 'body', 'resolved_at', 'deleted_at',
                    $table.'.created_at', $table.'.updated_at',
                    'users.name as author_name', 'author_id',
                ]);
            $eventColumn = $table === 'conversation_comments' ? 'conversation_comment_id' : 'document_comment_id';
            $mentions = DB::table('discussion_mention_events')->join('users', 'users.id', '=', 'recipient_id')
                ->join('organization_members', 'organization_members.user_id', '=', 'users.id')
                ->where('organization_members.organization_id', $workspace->organizationId)
                ->whereIn($eventColumn, array_map(fn ($item) => $item->id, $page->items()))
                ->orderBy('discussion_mention_events.id')->get([$eventColumn, 'users.name'])->groupBy($eventColumn);
            $page->through(function (object $comment) use ($workspace, $mentions) {
                $comment->mine = (int) $comment->author_id === $workspace->userId;
                unset($comment->author_id);
                if ($comment->deleted_at !== null) {
                    $comment->author_name = null;
                }
                $comment->mentions = $comment->deleted_at === null ? ($mentions[$comment->id] ?? collect())->pluck('name') : [];

                return $comment;
            });

            return ['comments' => $page, 'unresolved' => $unresolved];
        });

        return response()->json($result)->header('Cache-Control', 'private, no-store');
    }

    public function store(Request $request, int $subject): JsonResponse
    {
        $data = $request->validate(['body' => ['required', 'string', 'max:3000'], 'parent_id' => ['nullable', 'integer', 'min:1'],
            'mentions' => ['sometimes', 'array', 'list', 'max:5'], 'mentions.*' => ['integer', 'distinct', 'min:1']]);
        $column = $this->isConversation($request) ? 'conversation_id' : 'document_id';
        $id = $this->withSubject($request, $subject, function (Workspace $workspace, Builder $comments) use ($data, $subject, $column) {
            $parent = $data['parent_id'] ?? null;
            if ($parent !== null) {
                $root = (clone $comments)->whereNull('parent_id')->where('id', $parent)->whereNull('deleted_at')->first();
                abort_unless($root, 404);
                abort_if($root->resolved_at !== null, 409, __('Reopen this discussion before replying.'));
            }

            $id = DB::table($comments->from)->insertGetId([
                $column => $subject, 'author_id' => $workspace->userId, 'parent_id' => $parent,
                'body' => $data['body'], 'created_at' => now(), 'updated_at' => now(),
            ]);
            foreach ($data['mentions'] ?? [] as $recipient) {
                abort_unless($this->mayMention($workspace, $column, $subject, (int) $recipient), 422, __('A mentioned member cannot access this discussion.'));
                $event = DB::table('discussion_mention_events')->insertGetId([
                    ($column === 'conversation_id' ? 'conversation_comment_id' : 'document_comment_id') => $id,
                    'recipient_id' => $recipient, 'created_at' => now(),
                ]);
                $preference = DB::table('review_notification_preferences')->where('organization_id', $workspace->organizationId)
                    ->where('user_id', $recipient)->value('mentions_enabled');
                if ($preference ?? true) {
                    DB::table('review_notifications')->insert([
                        'organization_id' => $workspace->organizationId, 'mention_event_id' => $event,
                        'user_id' => $recipient, 'created_at' => now(),
                    ]);
                }
            }
            $this->record($comments, $id, $parent === null ? 'posted' : 'replied', $workspace, $subject,
                $root->author_id ?? null, $data['mentions'] ?? []);

            return $id;
        });

        return response()->json(['id' => $id], 201)->header('Cache-Control', 'private, no-store');
    }

    public function mentions(Request $request, int $subject): JsonResponse
    {
        $data = $request->validate(['q' => ['required', 'string', 'min:2', 'max:100']]);
        $column = $this->isConversation($request) ? 'conversation_id' : 'document_id';
        $matches = $this->withSubject($request, $subject, function (Workspace $workspace) use ($data, $column, $subject) {
            return DB::table('organization_members')->join('users', 'users.id', '=', 'organization_members.user_id')
                ->where('organization_id', $workspace->organizationId)->where('users.id', '<>', $workspace->userId)
                ->whereRaw("LOWER(users.name) LIKE ? ESCAPE '!'", [Workspace::literalSearch($data['q'])])
                ->orderBy('users.name')->orderBy('users.id')->limit(30)->get(['users.id', 'users.name'])
                ->filter(fn ($user) => $this->mayMention($workspace, $column, $subject, (int) $user->id))
                ->take(8)->values();
        });

        return response()->json($matches)->header('Cache-Control', 'private, no-store');
    }

    private function mayMention(Workspace $workspace, string $column, int $subject, int $recipient): bool
    {
        if ($recipient === $workspace->userId) {
            return false;
        }
        $participant = new Workspace($recipient, $workspace->organizationId);
        if ($column === 'document_id') {
            return $participant->documents()->whereKey($subject)->where('status', 'ready')->exists();
        }
        if (! DB::table('organization_members')->where(['organization_id' => $workspace->organizationId, 'user_id' => $recipient])->exists()) {
            return false;
        }

        return $participant->canDiscussConversation(Conversation::findOrFail($subject));
    }

    public function history(Request $request, int $subject): JsonResponse
    {
        $request->validate(['page' => ['sometimes', 'integer', 'min:1', 'max:10000']]);
        $events = $this->withSubject($request, $subject, function (Workspace $workspace, Builder $comments) {
            $key = $this->eventColumn($comments);

            return DB::table('discussion_events')->whereIn($key, $comments->select('id'))
                ->latest('id')->simplePaginate(20, ['id', 'action', 'created_at', $key.' as comment_id']);
        });

        return response()->json($events)->header('Cache-Control', 'private, no-store');
    }

    private function eventColumn(Builder $comments): string
    {
        return $comments->from === 'conversation_comments' ? 'conversation_comment_id' : 'document_comment_id';
    }

    private function record(Builder $comments, int $id, string $action, Workspace $workspace, int $subject,
        ?int $recipient = null, array $mentions = []): void
    {
        $event = DB::table('discussion_events')->insertGetId([$this->eventColumn($comments) => $id, 'action' => $action, 'created_at' => now()]);
        $conversation = $comments->from === 'conversation_comments';
        if ($action === 'removed') {
            return;
        }
        $recipient ??= (int) DB::table($conversation ? 'conversations' : 'documents')->where('id', $subject)->value('user_id');
        if (in_array($recipient, array_map('intval', $mentions), true)
            || ! $this->mayMention($workspace, $conversation ? 'conversation_id' : 'document_id', $subject, $recipient)) {
            return;
        }
        $this->notifications->record($workspace->organizationId, $recipient, 'discussion_'.$action, 'discussion:'.$event,
            document: $conversation ? null : $subject, conversation: $conversation ? $subject : null, discussionEvent: $event);
    }

    public function update(Request $request, int $subject, int $comment): Response
    {
        $data = $request->validate(['body' => ['required_without:resolved', 'string', 'max:3000'],
            'resolved' => ['required_without:body', 'boolean']]);
        $conversation = $this->isConversation($request);
        $this->withSubject($request, $subject, function (Workspace $workspace, Builder $comments) use ($data, $comment, $conversation, $subject) {
            $target = $comments->where('id', $comment)->whereNull('deleted_at');
            $record = $target->firstOrFail();
            if (array_key_exists('body', $data)) {
                abort_unless((int) $record->author_id === $workspace->userId, 403);
            }
            if (array_key_exists('resolved', $data) && (int) $record->author_id !== $workspace->userId) {
                if ($conversation) {
                    abort_unless($workspace->conversations()->whereKey($subject)->exists(), 403);
                } else {
                    $workspace->authorize(write: true);
                }
            }
            abort_if(array_key_exists('resolved', $data) && $record->parent_id !== null, 422);
            $target->update([
                ...isset($data['body']) ? ['body' => $data['body']] : [],
                ...array_key_exists('resolved', $data) ? ['resolved_at' => $data['resolved'] ? now() : null] : [],
                'updated_at' => now(),
            ]);
            if (isset($data['body']) && $data['body'] !== $record->body) {
                $this->record($comments, $comment, 'edited', $workspace, $subject);
            }
            if (array_key_exists('resolved', $data) && (bool) $data['resolved'] !== ($record->resolved_at !== null)) {
                $this->record($comments, $comment, $data['resolved'] ? 'resolved' : 'reopened', $workspace, $subject,
                    (int) $record->author_id === $workspace->userId ? null : (int) $record->author_id);
            }
        });

        return response()->noContent();
    }

    public function destroy(Request $request, int $subject, int $comment): Response
    {
        $this->withSubject($request, $subject, function (Workspace $workspace, Builder $comments) use ($comment, $subject) {
            $target = $comments->where('id', $comment)->whereNull('deleted_at');
            $record = $target->firstOrFail();
            abort_unless((int) $record->author_id === $workspace->userId, 403);
            $target->update(['body' => null, 'deleted_at' => now(), 'updated_at' => now()]);
            DB::table('discussion_mention_events')->where(
                $this->eventColumn($comments), $comment,
            )->delete();
            $this->record($comments, $comment, 'removed', $workspace, $subject);
        });

        return response()->noContent();
    }

    private function isConversation(Request $request): bool
    {
        return $request->routeIs('conversation.discussion.*');
    }

    private function withSubject(Request $request, int $subject, Closure $action): mixed
    {
        $workspace = Workspace::from($request);
        abort_if($workspace->organizationId === null, 404);
        if ($this->isConversation($request)) {
            return DB::transaction(function () use ($workspace, $subject, $action) {
                Organization::query()->lockForUpdate()->findOrFail($workspace->organizationId, ['id']);
                $workspace->authorize(lock: true);
                $thread = Conversation::where('organization_id', $workspace->organizationId)->lockForUpdate()->findOrFail($subject);
                $ids = $workspace->lockConversationSources($thread);
                abort_unless($workspace->canDiscussConversation($thread), 404);
                $messages = $thread->messages()->reorder()->select(['id', 'sources', 'context_document_ids'])->cursor();
                abort_unless($workspace->hasTrackedEvidence($messages, $ids), 404);

                return $action($workspace, DB::table('conversation_comments')->where('conversation_comments.conversation_id', $subject));
            }, attempts: 3);
        }
        $visible = $workspace->documents()->where('status', 'ready')->whereKey($subject);
        $visible->firstOrFail(['id']);

        return DB::transaction(function () use ($workspace, $subject, $visible, $action) {
            Organization::query()->lockForUpdate()->findOrFail($workspace->organizationId, ['id']);
            $workspace->authorize(lock: true);
            Document::where('organization_id', $workspace->organizationId)->lockForUpdate()->findOrFail($subject, ['id']);
            $visible->firstOrFail(['id']);

            return $action($workspace, DB::table('document_comments')->where('document_comments.document_id', $subject));
        }, attempts: 3);
    }
}
