<?php

namespace App\Http\Controllers;

use App\Models\Conversation;
use App\Models\Document;
use App\Models\Organization;
use App\Models\WorkspaceReview;
use App\Policies\WorkspaceReviewPolicy;
use App\Services\ReviewActivity;
use App\Services\Workspace;
use Closure;
use Illuminate\Database\Query\Builder;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Support\Carbon;
use Illuminate\Support\Facades\DB;
use Illuminate\Validation\Rule;

class WorkspaceReviewController extends Controller
{
    private const CLOSED = ['canceled', 'completed'];

    public function __construct(private readonly WorkspaceReviewPolicy $policy, private readonly ReviewActivity $activity) {}

    public function index(Request $request): JsonResponse
    {
        $data = $request->validate(['scope' => ['required', 'in:assigned,requested'], 'before' => ['sometimes', 'integer', 'min:1']]);

        return $this->transaction($request, function (Workspace $workspace) use ($data) {
            $query = WorkspaceReview::where('organization_id', $workspace->organizationId)
                ->when(isset($data['before']), fn ($query) => $query->where('id', '<', $data['before']));
            if ($data['scope'] === 'requested') {
                $query->where('requester_id', $workspace->userId);
            } else {
                $query->whereExists(DB::table('workspace_reviewers')->selectRaw('1')
                    ->whereColumn('workspace_review_id', 'workspace_reviews.id')->where('user_id', $workspace->userId));
            }
            $items = [];
            foreach ($query->lazyByIdDesc(50) as $review) {
                $subject = $this->policy->subject($workspace, $review, lock: true);
                if ($subject !== null) {
                    $items[] = $this->summary($review, $subject);
                }
                if (count($items) === 21) {
                    break;
                }
            }

            return $this->privateResponse([
                'data' => array_slice($items, 0, 20), 'next_before' => count($items) === 21 ? $items[19]['id'] : null,
            ]);
        });
    }

    public function store(Request $request): JsonResponse
    {
        $data = $request->validate([
            'type' => ['required', 'in:document,conversation'], 'subject_id' => ['required', 'integer', 'min:1'],
            ...$this->assignmentRules(),
        ]);

        return $this->transaction($request, function (Workspace $workspace) use ($data) {
            $document = $data['type'] === 'document';
            if ($document) {
                $subject = $workspace->documents()->where('status', 'ready')->lockForUpdate()->findOrFail($data['subject_id']);
                $revision = $subject->index_generation;
            } else {
                $subject = $workspace->conversations()->where('tracks_access', true)->lockForUpdate()->findOrFail($data['subject_id']);
                $revision = $subject->messages()->reorder()->max('id');
                abort_if($revision === null, 422, __('Add a message before requesting review.'));
            }
            $review = WorkspaceReview::create([
                'organization_id' => $workspace->organizationId, 'requester_id' => $workspace->userId,
                'document_id' => $document ? $subject->id : null, 'conversation_id' => $document ? null : $subject->id,
                'subject_revision' => $revision, 'deadline' => isset($data['deadline']) ? Carbon::parse($data['deadline'])->utc() : null,
                'state' => 'pending', 'revision' => 1,
            ]);
            abort_unless($this->policy->subject($workspace, $review, lock: true), 404);
            $this->changeAssignments($workspace, $review, $data['reviewer_ids']);
            $this->activity->record($review, $workspace->userId, 'requested', deadline: $review->deadline);

            return $this->privateResponse($this->summary($review, $subject), 201);
        });
    }

    public function show(Request $request, int $review): JsonResponse
    {
        $request->validate(['before_event' => ['sometimes', 'integer', 'min:1']]);

        return $this->transaction($request, function (Workspace $workspace) use ($review, $request) {
            [$record, $subject] = $this->visible($workspace, $review);
            $events = DB::table('workspace_review_events')->where('workspace_review_id', $record->id)
                ->when($request->filled('before_event'), fn ($query) => $query->where('id', '<', $request->integer('before_event')))
                ->orderByDesc('id')->limit(21)->get(['id', 'actor_id', 'reviewer_id', 'action', 'explanation', 'deadline', 'created_at']);
            $reviewers = $this->reviewers($record)->join('users', 'users.id', '=', 'workspace_reviewers.user_id')
                ->orderBy('users.name')->get(['users.id', 'users.name', 'workspace_reviewers.state']);
            $assignment = $reviewers->firstWhere('id', $workspace->userId);

            return $this->privateResponse([
                ...$this->summary($record, $subject), 'can_manage' => $record->requester_id === $workspace->userId,
                'my_state' => $assignment?->state, 'reviewers' => $reviewers,
                'events' => $events->take(20)->values(), 'next_event_before' => $events->count() === 21 ? $events[19]->id : null,
            ]);
        });
    }

    public function assignments(Request $request, int $review): JsonResponse
    {
        $data = $request->validate([...$this->assignmentRules(), 'revision' => ['required', 'integer', 'min:1']]);

        return $this->transaction($request, function (Workspace $workspace) use ($review, $data) {
            [$record, $subject] = $this->visible($workspace, $review);
            abort_unless($record->requester_id === $workspace->userId, 403);
            $this->expectRevision($record, $data);
            $this->changeAssignments($workspace, $record, $data['reviewer_ids']);
            if (array_key_exists('deadline', $data)) {
                $record->deadline = isset($data['deadline']) ? Carbon::parse($data['deadline'])->utc() : null;
                if ($record->isDirty('deadline')) {
                    $this->activity->record($record, $workspace->userId, 'deadline_changed', deadline: $record->deadline);
                }
            }
            $record->state = $this->aggregate($record);
            $record->revision++;
            $record->save();

            return $this->privateResponse($this->summary($record, $subject));
        });
    }

    public function transition(Request $request, int $review): JsonResponse
    {
        $data = $request->validate([
            'revision' => ['required', 'integer', 'min:1'],
            'action' => ['required', Rule::in(['in_progress', 'approved', 'changes_requested', 'rejected', 'canceled', 'completed', 'comment'])],
            'explanation' => ['nullable', 'string', 'max:3000', 'required_if:action,changes_requested,rejected,comment'],
        ]);

        return $this->transaction($request, function (Workspace $workspace) use ($review, $data) {
            [$record, $subject] = $this->visible($workspace, $review);
            $this->expectRevision($record, $data);
            $action = $data['action'];
            $reviewer = null;
            if (in_array($action, self::CLOSED, true)) {
                abort_unless($record->requester_id === $workspace->userId, 403);
                if ($action === 'completed') {
                    abort_unless($record->state === 'approved', 409, __('Every reviewer must approve before completion.'));
                    foreach ($this->reviewers($record)->pluck('user_id') as $id) {
                        abort_unless($this->policy->subject(new Workspace((int) $id, $workspace->organizationId), $record),
                            409, __('An assigned reviewer lost access. Update the assignments first.'));
                    }
                }
                $record->state = $action;
            } elseif ($action !== 'comment') {
                $assignment = $this->reviewers($record)->where('user_id', $workspace->userId);
                $state = $assignment->value('state');
                abort_if($state === null, 403);
                abort_unless(in_array($state, ['pending', 'in_progress'], true) && $state !== $action,
                    409, __('This reviewer already recorded a decision.'));
                $assignment->update(['state' => $action]);
                $reviewer = $workspace->userId;
                $record->state = $this->aggregate($record);
            }
            $this->activity->record($record, $workspace->userId, $action, $reviewer, $data['explanation'] ?? null);
            $record->revision++;
            $record->save();

            return $this->privateResponse($this->summary($record, $subject));
        });
    }

    public function notifications(Request $request): JsonResponse
    {
        $data = $request->validate(['before' => ['sometimes', 'integer', 'min:1']]);

        return $this->transaction($request, function (Workspace $workspace) use ($data) {
            $items = [];
            $unread = 0;
            foreach ($this->visibleNotifications($workspace) as $item) {
                $unread += (int) ($item->read_at === null);
                if (count($items) < 21 && (! isset($data['before']) || $item->id < $data['before'])) {
                    $items[] = $item;
                }
            }

            $preference = $workspace->organizationId === null ? null : $this->notificationPreference($workspace)->first();

            return $this->privateResponse([
                'data' => array_slice($items, 0, 20), 'unread' => $unread,
                'next_before' => count($items) === 21 ? $items[19]->id : null,
                'enabled' => (bool) ($preference->enabled ?? true),
                'mentions_enabled' => (bool) ($preference->mentions_enabled ?? true),
                'activity_enabled' => (bool) ($preference->activity_enabled ?? true),
                'account_scope' => $workspace->organizationId === null,
            ]);
        }, allowPersonal: true);
    }

    public function readNotifications(Request $request): JsonResponse
    {
        $data = $request->validate(['id' => ['required_without:all', 'integer', 'min:1'],
            'all' => ['required_without:id', 'boolean', Rule::prohibitedIf($request->has('id'))]]);
        abort_unless(isset($data['id']) || (bool) ($data['all'] ?? false), 422, __('Choose one notification or mark all as read.'));

        return $this->transaction($request, function (Workspace $workspace) use ($data) {
            $count = 0;
            $at = now();
            foreach ($this->visibleNotifications($workspace, $data['id'] ?? null) as $item) {
                $count++;
                if ($item->read_at === null) {
                    DB::table('review_notifications')->where('id', $item->id)->whereNull('read_at')->update(['read_at' => $at]);
                }
            }
            abort_if(isset($data['id']) && $count === 0, 404);

            return $this->privateResponse(['ok' => true]);
        }, allowPersonal: true);
    }

    public function notificationPreferences(Request $request): JsonResponse
    {
        $data = $request->validate(['enabled' => ['required_without_all:mentions_enabled,activity_enabled', 'boolean'],
            'mentions_enabled' => ['required_without_all:enabled,activity_enabled', 'boolean'],
            'activity_enabled' => ['required_without_all:enabled,mentions_enabled', 'boolean']]);

        return $this->transaction($request, function (Workspace $workspace) use ($data) {
            $this->notificationPreference($workspace)->updateOrInsert([
                'organization_id' => $workspace->organizationId, 'user_id' => $workspace->userId,
            ], $data);

            return $this->privateResponse(array_map('boolval', $data));
        });
    }

    private function notificationPreference(Workspace $workspace): Builder
    {
        return DB::table('review_notification_preferences')
            ->where('organization_id', $workspace->organizationId)->where('user_id', $workspace->userId);
    }

    private function visibleNotifications(Workspace $workspace, ?int $id = null): \Generator
    {
        $query = DB::table('review_notifications as notifications')
            ->leftJoin('workspace_review_events as events', 'events.id', '=', 'notifications.event_id')
            ->leftJoin('discussion_mention_events as mentions', 'mentions.id', '=', 'notifications.mention_event_id')
            ->leftJoin('document_comments as doc_comments', 'doc_comments.id', '=', 'mentions.document_comment_id')
            ->leftJoin('conversation_comments as thread_comments', 'thread_comments.id', '=', 'mentions.conversation_comment_id')
            ->leftJoin('discussion_events as discussion', 'discussion.id', '=', 'notifications.discussion_event_id')
            ->leftJoin('document_comments as activity_doc_comment', 'activity_doc_comment.id', '=', 'discussion.document_comment_id')
            ->leftJoin('conversation_comments as activity_thread_comment', 'activity_thread_comment.id', '=', 'discussion.conversation_comment_id')
            ->leftJoin('workspace_invitations as invitation', 'invitation.id', '=', 'notifications.invitation_id')
            ->where('notifications.user_id', $workspace->userId)
            ->where('notifications.account_scope', $workspace->organizationId === null)
            ->when($workspace->organizationId !== null, fn ($query) => $query->where('notifications.organization_id', $workspace->organizationId))
            ->where(fn ($query) => $query->whereNull('notifications.discussion_event_id')
                ->orWhere(fn ($active) => $active->whereNull('activity_doc_comment.deleted_at')->whereNull('activity_thread_comment.deleted_at')))
            ->where(fn ($query) => $query->whereNull('notifications.invitation_id')->orWhere(fn ($active) => $active
                ->whereColumn('invitation.recipient_id', 'notifications.user_id')
                ->whereColumn('invitation.organization_id', 'notifications.organization_id')
                ->whereNull('invitation.revoked_at')->whereNull('invitation.accepted_at')->where('invitation.expires_at', '>', now())))
            ->where('notifications.created_at', '>=', now()->subDays(ReviewActivity::NOTIFICATION_RETENTION_DAYS))
            ->when($id !== null, fn ($query) => $query->where('notifications.id', $id))
            ->select('notifications.id', 'notifications.read_at', 'notifications.created_at', 'events.action',
                'notifications.activity_action', 'events.workspace_review_id as review_id')
            ->selectRaw('COALESCE(doc_comments.document_id, notifications.activity_document_id) as document_id')
            ->selectRaw('COALESCE(thread_comments.conversation_id, notifications.activity_conversation_id) as conversation_id');
        $visible = [];
        foreach ($query->lazyByIdDesc(100, 'notifications.id', 'id') as $item) {
            $action = $item->activity_action;
            if (in_array($action, ['share_revoked', 'document_access_revoked', 'member_removed',
                'member_added', 'member_role_changed', 'invitation_received', 'invitation_accepted'], true)) {
                $item->document_id = null;
                $item->conversation_id = null;
                $allowed = true;
            } elseif ($item->review_id !== null) {
                $key = 'review:'.$item->review_id;
                $allowed = $visible[$key] ??= $this->visibleReviewNotification($workspace, (int) $item->review_id);
            } elseif ($item->conversation_id !== null) {
                $snapshot = in_array($action, ['share_granted', 'share_updated'], true);
                $key = ($snapshot ? 'snapshot:' : 'conversation:').$item->conversation_id;
                $thread = $visible[$key] ??= $this->visibleNotificationConversation($workspace, (int) $item->conversation_id, $snapshot);
                $allowed = $thread !== false;
                $item->conversation_owned = $thread !== false && $thread->user_id === $workspace->userId;
                $item->shared_snapshot = $snapshot;
            } elseif ($item->document_id !== null) {
                $discussion = $action === null || str_starts_with($action, 'discussion_');
                $key = ($discussion ? 'discussion-document:' : 'document:').$item->document_id;
                $allowed = $visible[$key] ??= $this->visibleNotificationDocument($workspace, (int) $item->document_id, $discussion);
            } else {
                continue;
            }
            if ($allowed) {
                $item->action ??= $action ?? 'mention';
                unset($item->activity_action);
                yield $item;
            }
        }
    }

    private function visibleReviewNotification(Workspace $workspace, int $id): bool
    {
        $review = WorkspaceReview::where('organization_id', $workspace->organizationId)->find($id);

        return $review !== null && ($review->requester_id === $workspace->userId
            || $this->reviewers($review)->where('user_id', $workspace->userId)->exists())
            && $this->policy->subject($workspace, $review, lock: true) !== null;
    }

    private function visibleNotificationDocument(Workspace $workspace, int $id, bool $requireReady): bool
    {
        Document::where('organization_id', $workspace->organizationId)->lockForUpdate()->find($id, ['id']);

        return $workspace->documents()->where('status', $requireReady ? '=' : '<>', $requireReady ? 'ready' : 'deleting')
            ->whereKey($id)->exists();
    }

    private function visibleNotificationConversation(Workspace $workspace, int $id, bool $snapshot): Conversation|false
    {
        $thread = Conversation::where('organization_id', $workspace->organizationId)->lockForUpdate()->find($id);
        if ($thread === null) {
            return false;
        }
        $ids = $workspace->lockConversationSources($thread);
        $messages = $thread->messages()->reorder()->select(['id', 'sources', 'context_document_ids']);
        if ($snapshot) {
            $boundary = $workspace->sharedConversations()->where('conversations.id', $id)
                ->value('conversation_shares.through_message_id');
            if ($boundary === null) {
                return false;
            }
            $messages->where('id', '<=', $boundary);
        } elseif (! $workspace->canDiscussConversation($thread)) {
            return false;
        }

        return $workspace->hasTrackedEvidence($messages->cursor(), $ids) ? $thread : false;
    }

    private function transaction(Request $request, Closure $callback, bool $allowPersonal = false): JsonResponse
    {
        $workspace = Workspace::from($request);
        if ($workspace->organizationId === null) {
            abort_unless($allowPersonal, 404);

            return DB::transaction(function () use ($workspace, $callback) {
                $organizations = DB::table('review_notifications')->where('user_id', $workspace->userId)
                    ->where('account_scope', true)->where('created_at', '>=', now()->subDays(ReviewActivity::NOTIFICATION_RETENTION_DAYS))
                    ->select('organization_id');
                Organization::whereIn('id', $organizations)->orderBy('id')->lockForUpdate()->pluck('id');

                return $callback($workspace);
            }, attempts: 3);
        }

        return DB::transaction(function () use ($workspace, $callback) {
            Organization::query()->lockForUpdate()->findOrFail($workspace->organizationId, ['id']);
            $workspace->authorize(lock: true);

            return $callback($workspace);
        }, attempts: 3);
    }

    private function visible(Workspace $workspace, int $id): array
    {
        $review = WorkspaceReview::where('organization_id', $workspace->organizationId)->lockForUpdate()->findOrFail($id);
        abort_unless($review->requester_id === $workspace->userId || $this->reviewers($review)
            ->where('user_id', $workspace->userId)->exists(), 404);
        $subject = $this->policy->subject($workspace, $review, lock: true);
        abort_unless($subject, 404);

        return [$review, $subject];
    }

    private function assignmentRules(): array
    {
        return ['reviewer_ids' => ['required', 'array', 'list', 'min:1', 'max:10'],
            'reviewer_ids.*' => ['required', 'integer', 'distinct', 'min:1'],
            'deadline' => ['sometimes', 'nullable', 'date', 'after:now']];
    }

    private function changeAssignments(Workspace $workspace, WorkspaceReview $review, array $ids): void
    {
        $current = $this->reviewers($review)->pluck('user_id')->map(fn ($id) => (int) $id)->all();
        $ids = array_map('intval', $ids);
        foreach ($ids as $id) {
            abort_unless($id !== $workspace->userId && $this->policy->subject(new Workspace($id, $workspace->organizationId), $review),
                422, __('A selected reviewer cannot access the review subject.'));
        }
        foreach (array_diff($current, $ids) as $id) {
            $this->reviewers($review)->where('user_id', $id)->delete();
            $this->activity->record($review, $workspace->userId, 'reviewer_removed', $id);
        }
        foreach (array_diff($ids, $current) as $id) {
            DB::table('workspace_reviewers')->insert(['workspace_review_id' => $review->id, 'user_id' => $id, 'state' => 'pending']);
            $this->activity->record($review, $workspace->userId, 'assigned', $id, deadline: $review->deadline);
        }
    }

    private function reviewers(WorkspaceReview $review): Builder
    {
        return DB::table('workspace_reviewers')->where('workspace_review_id', $review->id);
    }

    private function aggregate(WorkspaceReview $review): string
    {
        $states = $this->reviewers($review)->pluck('state')->unique()->values()->all();
        foreach (['rejected', 'changes_requested'] as $decision) {
            if (in_array($decision, $states, true)) {
                return $decision;
            }
        }

        return count($states) === 1 && $states[0] !== 'in_progress' ? $states[0] : 'in_progress';
    }

    private function expectRevision(WorkspaceReview $review, array $data): void
    {
        abort_unless($review->revision === (int) $data['revision'] && ! in_array($review->state, self::CLOSED, true),
            409, __('The review changed or is closed. Refresh it before continuing.'));
    }

    private function summary(WorkspaceReview $review, Document|Conversation $subject): array
    {
        return [
            ...$review->only(['id', 'state', 'revision', 'deadline', 'created_at', 'updated_at']),
            'subject_id' => $subject->id, 'type' => $review->document_id !== null ? 'document' : 'conversation',
            'title' => $subject instanceof Document ? $subject->name : $subject->title,
            'overdue' => in_array($review->state, ['pending', 'in_progress'], true) && ($review->deadline?->isPast() ?? false),
        ];
    }

    private function privateResponse(array $payload, int $status = 200): JsonResponse
    {
        return response()->json($payload, $status)->header('Cache-Control', 'private, no-store');
    }
}
