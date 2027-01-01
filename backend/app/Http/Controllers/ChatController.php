<?php

namespace App\Http\Controllers;

use App\Models\Conversation;
use App\Models\Document;
use App\Models\Message;
use App\Services\AiService;
use App\Services\Workspace;
use App\Services\WorkspaceUsage;
use Illuminate\Database\Eloquent\ModelNotFoundException;
use Illuminate\Database\Eloquent\Relations\HasMany;
use Illuminate\Http\Client\ConnectionException;
use Illuminate\Http\Client\RequestException;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Http\Response;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Log;
use Illuminate\Support\Str;
use Laravel\Sanctum\PersonalAccessToken;
use Symfony\Component\HttpFoundation\StreamedResponse;
use Symfony\Component\HttpKernel\Exception\HttpExceptionInterface;
use Throwable;

class ChatController extends Controller
{
    public function models(AiService $ai): array
    {
        try {
            return $ai->models();
        } catch (ConnectionException|RequestException) {
            return [];
        }
    }

    public function index(Request $request)
    {
        $filter = $request->validate(['q' => ['nullable', 'string', 'max:120']]);
        $workspace = Workspace::from($request);
        $query = filled($filter['q'] ?? null)
            ? $workspace->searchConversations($filter['q']) : $workspace->conversations();

        return $query->latest('updated_at')->latest('id')->paginate(20);
    }

    public function show(Request $request, int $conversation, AiService $ai)
    {
        $workspace = Workspace::from($request);
        $thread = $workspace->conversations()->with('messages')->findOrFail($conversation);
        $this->verifyConversationIndex($workspace, $conversation, $ai);
        $topics = $thread->messages->where('role', 'user')->pluck('content')
            ->map(fn (string $text) => Str::limit(Str::squish($text), 160))
            ->unique()->take(-4)->values();

        return response()->json([...$thread->toArray(), 'recent_topics' => $topics]);
    }

    private function verifyConversationIndex(Workspace $workspace, int $conversation, AiService $ai): void
    {
        if (Document::requiresScreening()) {
            $ids = DB::table('conversation_documents')->where('conversation_id', $conversation)->pluck('document_id')->all();
            $ai->verifyScreenedIndex($workspace, $ids);
            $workspace->conversations()->findOrFail($conversation);
        }
    }

    public function destroy(Request $request, int $conversation): Response
    {
        $workspace = Workspace::from($request);
        DB::transaction(function () use ($workspace, $conversation) {
            $workspace->authorize(lock: true);
            $thread = $workspace->conversations()->lockForUpdate()->findOrFail($conversation);
            $thread->delete();
        });

        return response()->noContent();
    }

    public function update(Request $request, int $conversation): JsonResponse
    {
        $data = $request->validate(['title' => ['required', 'string', 'max:100']]);
        $workspace = Workspace::from($request);
        $thread = DB::transaction(function () use ($workspace, $conversation, $data): Conversation {
            $workspace->authorize(lock: true);
            $thread = $workspace->conversations()->lockForUpdate()->findOrFail($conversation);
            if ($workspace->organizationId !== null) {
                $dependencies = DB::table('conversation_documents')->where('conversation_id', $thread->id)->pluck('document_id');
                Document::where('organization_id', $workspace->organizationId)->whereIntegerInRaw('id', $dependencies)
                    ->orderBy('id')->lockForUpdate()->pluck('id');
                $workspace->conversations()->findOrFail($conversation);
            }
            $thread->update(['title' => $data['title']]);

            return $thread;
        }, attempts: 3);

        return response()->json($thread->only(['id', 'title']))->header('Cache-Control', 'private, no-store');
    }

    private function prepare(Request $request, bool $stream, AiService $ai): array
    {
        $started = hrtime(true);
        $regenerating = $stream && $request->filled('regenerate_message_id');
        $data = $request->validate([
            'question' => $regenerating ? ['missing'] : ['required', 'string', 'max:4000'],
            'document_ids' => [$regenerating ? 'missing' : 'present', 'array', 'list', 'max:20'],
            'document_ids.*' => ['required', 'integer', 'distinct', 'min:1'],
            'conversation_id' => ['required_with:regenerate_message_id', 'nullable', 'integer', 'min:1'],
            'model' => ['nullable', 'string', 'max:100'],
            'regenerate_message_id' => $stream ? ['sometimes', 'required', 'integer', 'min:1'] : ['missing'],
            ...($stream ? ['client_turn_id' => ['required', 'uuid']] : []),
        ]);
        $workspace = Workspace::from($request);
        $conversation = isset($data['conversation_id'])
            ? $workspace->conversations()->findOrFail($data['conversation_id']) : null;
        if ($conversation !== null) {
            $this->verifyConversationIndex($workspace, $conversation->id, $ai);
        }
        $messages = $conversation?->messages();
        if ($regenerating) {
            $target = $conversation->messages()->where('role', 'assistant')->findOrFail($data['regenerate_message_id']);
            $prompt = $conversation->messages()->where('role', 'user')->where('id', '<', $target->id)
                ->reorder('id', 'desc')->firstOrFail();
            abort_unless(is_array($target->context_document_ids) && $target->context_document_ids === $prompt->context_document_ids,
                409, 'The source selection for this answer could not be verified.');
            $data['question'] = $prompt->content;
            $data['document_ids'] = $target->context_document_ids;
            $messages->where('id', '<', $prompt->id);
        }
        $generations = $workspace->documents()->whereIn('id', $data['document_ids'])->retrievable()
            ->orderBy('id')->pluck('index_generation', 'id')->all();
        abort_unless(count($generations) === count($data['document_ids']), 422, 'Select current indexed versions from this workspace.');
        $history = $data['document_ids'] === [] ? $this->generalHistory($messages)
            : ($messages?->where('role', 'user')->reorder('id', 'desc')->limit(12)
                ->get(['id', 'content', 'context_document_ids'])
                ->filter(fn ($message) => $message->context_document_ids
                    && ! array_diff($message->context_document_ids, $data['document_ids']))
                ->take(3)->reverse()->values()->map(fn ($message) => mb_substr($message->content, 0, 1000))->all() ?? []);
        Log::info('knowledge.chat_stage', ['request_id' => $request->attributes->get('request_id'),
            'stage' => 'authorization_and_history', 'latency_ms' => $this->elapsed($started)]);

        return [$workspace, $data, $conversation, $generations, $history];
    }

    private function generalHistory(?HasMany $messages): array
    {
        if ($messages === null) {
            return [];
        }

        $answer = null;
        foreach ($messages->reorder('id', 'desc')->limit(12)->get(['id', 'role', 'content', 'context_document_ids']) as $message) {
            if ($message->role === 'assistant') {
                $answer ??= $message;
            } elseif ($message->role === 'user' && $message->context_document_ids === [] && $answer?->context_document_ids === []) {
                return [
                    ['role' => 'user', 'content' => mb_substr($message->content, 0, 1000)],
                    ['role' => 'assistant', 'content' => mb_substr($answer->content, 0, 1000)],
                ];
            } else {
                $answer = null;
            }
        }

        return [];
    }

    public function store(Request $request, AiService $ai, WorkspaceUsage $usage): JsonResponse
    {
        [$workspace, $data, $conversation, $generations, $history] = $this->prepare($request, false, $ai);
        $initialPolicy = $ai->providerPolicy($workspace->indexOwner(), $workspace->userId, $data['document_ids'], $data['model'] ?? null);
        $usage->reserve($workspace);
        $start = hrtime(true);
        try {
            $answer = $ai->chat($workspace->indexOwner(), $data['document_ids'], $data['question'], $data['model'] ?? null, $history, $workspace->userId);
        } catch (RequestException $error) {
            $usage->record($workspace, $this->elapsed($start), null);
            if ($error->response->status() === 429 && $error->response->header('X-Provider-Error') === 'provider_budget_exceeded') {
                return response()->json(['message' => __('The workspace reached its external AI budget.')], 429);
            }
            if ($error->response->status() === 403) {
                return response()->json(['message' => __('This workspace has not enabled provider processing.')], 403);
            }
            if ($error->response->status() === 422) {
                return response()->json(['message' => 'Check the selected model and reindex documents if you changed retrieval mode.'], 422);
            }

            return response()->json(['message' => 'The AI service could not answer. Check its configuration and try again.'], 503);
        } catch (ConnectionException) {
            $usage->record($workspace, $this->elapsed($start), null);

            return response()->json(['message' => 'The AI service could not answer. Check its configuration and try again.'], 503);
        }
        $latency = $this->elapsed($start);
        $usage->record($workspace, $latency, $answer);
        Log::info('knowledge.answer_received', ['latency_ms' => $latency, 'document_count' => count($generations)]);
        $answer['latency_ms'] = $latency;
        abort_unless($initialPolicy === $ai->providerPolicy($workspace->indexOwner(), $workspace->userId, $data['document_ids'], $data['model'] ?? null), 409);

        return response()->json($this->saveTurn($workspace, $data, $conversation, $answer, $generations, $ai));
    }

    public function stream(Request $request, AiService $ai, WorkspaceUsage $usage): StreamedResponse
    {
        [$workspace, $data, $conversation, $generations, $history] = $this->prepare($request, true, $ai);
        $target = isset($data['regenerate_message_id']) ? (int) $data['regenerate_message_id'] : null;
        $key = hash('sha256', json_encode([$workspace->userId, $workspace->indexOwner(), $data,
            ...($target === null ? [] : [$generations]),
        ], JSON_THROW_ON_ERROR));
        $credential = $request->user()->currentAccessToken();
        $policy = fn () => $ai->providerPolicy($workspace->indexOwner(), $workspace->userId, $data['document_ids'], $data['model'] ?? null);
        $initialPolicy = $policy();
        $requestId = $request->attributes->get('request_id');
        $authorize = function () use ($workspace, $data, $conversation, $credential, $policy, $initialPolicy, $generations): void {
            if ($credential instanceof PersonalAccessToken) {
                $current = $credential->fresh();
                abort_if($current === null || $current->expires_at?->isPast(), 401);
            }
            $workspace->authorize();
            if ($conversation !== null) {
                $workspace->conversations()->findOrFail($conversation->id);
            }
            $current = $workspace->documents()->whereIn('id', $data['document_ids'])->retrievable()
                ->orderBy('id')->pluck('index_generation', 'id')->all();
            abort_unless($current === $generations && $initialPolicy === $policy(), 409);
        };

        return response()->stream(function () use ($workspace, $data, $conversation, $history, $key, $ai, $usage, $authorize, $generations, $requestId, $target) {
            $emit = static function (array $event): void {
                echo json_encode($event, JSON_THROW_ON_ERROR | JSON_INVALID_UTF8_SUBSTITUTE)."\n";
                if (! app()->runningUnitTests()) {
                    if (ob_get_level() > 0) {
                        ob_flush();
                    }
                    flush();
                }
            };
            $start = hrtime(true);
            $reserved = false;
            $answer = null;
            $lock = Cache::lock($target === null ? 'chat-turn:'.$key : 'chat-regeneration:'.$target, 190);
            $ownsLock = false;
            $previousAbort = ignore_user_abort(true);
            $outcome = 'started';
            $phase = 'initial_authorization';
            $status = 200;
            $exception = null;
            $reason = null;
            try {
                $authorize();
                abort_unless($ownsLock = $lock->get(), 409);
                $saved = Message::query()->where('client_turn_key', $key)->first();
                if ($saved !== null) {
                    $thread = $workspace->conversations()->findOrFail($saved->conversation_id);
                    abort_if($conversation !== null && $conversation->id !== $thread->id, 409);
                    $this->verifyConversationIndex($workspace, $thread->id, $ai);
                    $emit(['type' => 'final', 'answer' => [
                        'conversation_id' => $thread->id, 'assistant_message_id' => $saved->id,
                        'answer' => $saved->content, 'sources' => $saved->sources, 'model' => $saved->model,
                    ]]);
                    $outcome = connection_aborted() ? 'client_disconnect' : 'replayed';

                    return;
                }
                if ($target !== null) {
                    $this->requireLatestAnswer($conversation, $target);
                }
                $usage->reserve($workspace);
                $reserved = true;
                $emit(['type' => 'status', 'stage' => $data['document_ids'] === [] ? 'generating' : 'retrieving']);
                if (connection_aborted()) {
                    $outcome = 'client_disconnect';

                    return;
                }
                $phase = 'reading_upstream';
                foreach ($ai->streamChat($workspace->indexOwner(), $data['document_ids'], $data['question'], $data['model'] ?? null, $history, $workspace->userId) as $event) {
                    if (connection_aborted()) {
                        $outcome = 'client_disconnect';

                        return;
                    }
                    if ($event['type'] !== 'heartbeat') {
                        $phase = 'reauthorization';
                        $authorize();
                        if ($event['type'] === 'claim') {
                            $ai->verifyScreenedIndex($workspace, array_keys($generations));
                        }
                    }
                    if ($event['type'] === 'error') {
                        $outcome = $event['code'] ?? 'upstream_error';
                        $status = $event['status'];
                        if ($outcome === 'document_index_missing') {
                            $phase = 'recording_missing_index';
                            DB::transaction(function () use ($workspace, $event, $generations) {
                                $workspace->authorize(lock: true);
                                foreach ($event['document_ids'] as $id) {
                                    $workspace->documents()->whereKey($id)->retrievable()
                                        ->where('index_generation', $generations[$id])
                                        ->update(['status' => 'failed', 'error' => 'The document index is missing. Retry indexing.']);
                                }
                            }, attempts: 3);
                            unset($event['document_ids']);
                        }
                    }
                    if ($event['type'] === 'final') {
                        $phase = 'persisting_final';
                        $answer = $event['answer'];
                        $answer['latency_ms'] = $this->elapsed($start);
                        $usage->record($workspace, $answer['latency_ms'], $answer);
                        $reserved = false;
                        $event['answer'] = $this->saveTurn($workspace, $data, $conversation, $answer, $generations, $ai, $key);
                        $outcome = 'final_persisted';
                    }
                    $phase = 'writing_downstream';
                    $emit($event);
                    if (connection_aborted()) {
                        $outcome = $outcome === 'final_persisted' ? 'client_disconnect_after_save' : 'client_disconnect';

                        return;
                    }
                    $phase = 'reading_upstream';
                }
            } catch (Throwable $error) {
                $status = match (true) {
                    $error instanceof HttpExceptionInterface => $error->getStatusCode(),
                    $error instanceof ModelNotFoundException => 404,
                    default => 503,
                };
                $exception = $error::class;
                $reason = in_array($error->getMessage(), ['incomplete_upstream_frame', 'upstream_final_missing', 'upstream_read_timeout'], true)
                    ? $error->getMessage() : null;
                $outcome = connection_aborted() ? 'client_disconnect' : 'exception';
                if ($outcome !== 'client_disconnect') {
                    $emit(['type' => 'error', 'status' => $status]);
                }
            } finally {
                Log::info('knowledge.chat_stream_end', [
                    'request_id' => $requestId, 'outcome' => $outcome, 'phase' => $phase, 'status' => $status,
                    'exception' => $exception, 'reason' => $reason, 'model' => $answer['model'] ?? null,
                    'latency_ms' => $this->elapsed($start),
                ]);
                try {
                    if ($reserved) {
                        $usage->record($workspace, $this->elapsed($start), $answer);
                    }
                } finally {
                    if ($ownsLock) {
                        $lock->release();
                    }
                    ignore_user_abort((bool) $previousAbort);
                }
            }
        }, 200, [
            'Content-Type' => 'application/x-ndjson; charset=UTF-8',
            'Cache-Control' => 'private, no-store, no-transform',
            'X-Accel-Buffering' => 'no',
        ]);
    }

    private function requireLatestAnswer(Conversation $conversation, int $target): void
    {
        $latest = $conversation->messages()->reorder('id', 'desc')->first(['id']);
        abort_unless($latest?->id === $target, 409, 'The conversation has changed. Refresh and try again.');
    }

    private function saveTurn(Workspace $workspace, array $data, ?Conversation $conversation, array $answer, array $generations, AiService $ai, ?string $key = null): array
    {
        unset($answer['configured_model']);
        $started = hrtime(true);
        $conversation = DB::transaction(function () use ($conversation, $workspace, $data, &$answer, $key, $generations, $ai) {
            $workspace->authorize(lock: true);
            if ($conversation !== null) {
                Conversation::whereKey($conversation->id)->lockForUpdate()->firstOrFail();
                if (isset($data['regenerate_message_id'])) {
                    $this->requireLatestAnswer($conversation, (int) $data['regenerate_message_id']);
                }
            }
            $prior = [];
            if ($workspace->organizationId !== null || Document::requiresScreening()) {
                if ($conversation !== null) {
                    $prior = DB::table('conversation_documents')->where('conversation_id', $conversation->id)
                        ->pluck('document_id')->all();
                }
                Document::where('organization_id', $workspace->organizationId)
                    ->whereIn('id', array_merge($prior, $data['document_ids']))->orderBy('id')->lockForUpdate()->pluck('id');
                if ($conversation !== null) {
                    $workspace->conversations()->findOrFail($conversation->id);
                }
            }
            $documents = $workspace->documents()->whereIn('id', $data['document_ids'])->retrievable()
                ->orderBy('id')->lockForUpdate()->get(['id', 'name', 'index_generation', 'sha256', 'version_number']);
            abort_unless($documents->pluck('index_generation', 'id')->all() === $generations, 409, 'The selected documents changed. Try again.');
            $ai->verifyScreenedIndex($workspace, array_values(array_unique(array_merge($prior, $documents->modelKeys()))));
            $names = $documents->pluck('name', 'id');
            foreach ($answer['sources'] as &$source) {
                $source['name'] = $names->get((int) $source['document_id']);
            }
            unset($source);
            $conversation ??= Conversation::create([
                'user_id' => $workspace->userId, 'organization_id' => $workspace->organizationId,
                'title' => Str::limit($data['question'], 100),
                'tracks_access' => true,
            ]);
            $contextDocuments = $data['document_ids'];
            if ($contextDocuments) {
                DB::table('conversation_documents')->insertOrIgnore($documents->map(fn (Document $document): array => [
                    'conversation_id' => $conversation->id, 'document_id' => $document->id,
                    'source_sha256' => Document::requiresScreening() ? $document->sha256 : null,
                    'source_version' => Document::requiresScreening() ? $document->version_number : null,
                ])->all());
            }
            if (! isset($data['regenerate_message_id'])) {
                $conversation->messages()->create([
                    'role' => 'user',
                    'content' => $data['question'],
                    'context_document_ids' => $contextDocuments,
                ]);
            }
            $message = $conversation->messages()->create([
                'role' => 'assistant', 'content' => $answer['answer'], 'sources' => $answer['sources'], 'model' => $answer['model'],
                'context_document_ids' => $contextDocuments,
                ...($key === null ? [] : ['client_turn_key' => $key]),
            ]);
            $answer['assistant_message_id'] = $message->id;
            $conversation->preferred_model = $data['model'] ?? null;
            $conversation->touch();

            return $conversation;
        });
        Log::info('knowledge.chat_stage', ['request_id' => request()->attributes->get('request_id'),
            'stage' => 'message_commit', 'latency_ms' => $this->elapsed($started)]);

        return ['conversation_id' => $conversation->id, ...$answer];
    }

    private function elapsed(int $start): int
    {
        return (int) ((hrtime(true) - $start) / 1_000_000);
    }
}
