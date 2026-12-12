<?php

namespace App\Http\Controllers;

use App\Models\Conversation;
use App\Models\Document;
use App\Models\Message;
use App\Models\Organization;
use App\Services\AiService;
use App\Services\Workspace;
use App\Services\WorkspaceUsage;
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

    public function show(Request $request, int $conversation)
    {
        $thread = Workspace::from($request)->conversations()->with('messages')->findOrFail($conversation);
        $topics = $thread->messages->where('role', 'user')->pluck('content')
            ->map(fn (string $text) => Str::limit(Str::squish($text), 160))
            ->unique()->take(-4)->values();

        return response()->json([...$thread->toArray(), 'recent_topics' => $topics]);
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

    private function prepare(Request $request, bool $stream): array
    {
        $started = hrtime(true);
        $data = $request->validate([
            'question' => ['required', 'string', 'max:4000'],
            'document_ids' => ['present', 'array', 'list', 'max:20'],
            'document_ids.*' => ['required', 'integer', 'distinct', 'min:1'],
            'conversation_id' => ['nullable', 'integer', 'min:1'],
            'model' => ['nullable', 'string', 'max:100'],
            ...($stream ? ['client_turn_id' => ['required', 'uuid']] : []),
        ]);
        $workspace = Workspace::from($request);
        $conversation = isset($data['conversation_id'])
            ? $workspace->conversations()->findOrFail($data['conversation_id']) : null;
        $generations = $workspace->documents()->whereIn('id', $data['document_ids'])->retrievable()
            ->orderBy('id')->pluck('index_generation', 'id')->all();
        abort_unless(count($generations) === count($data['document_ids']), 422, 'Select current indexed versions from this workspace.');
        $history = $conversation?->messages()->where('role', 'user')->reorder('id', 'desc')->limit(12)
            ->get(['id', 'content', 'context_document_ids'])
            ->filter(fn ($message) => $message->context_document_ids
                && ! array_diff($message->context_document_ids, $data['document_ids']))
            ->take(3)->reverse()->values()->map(fn ($message) => mb_substr($message->content, 0, 1000))->all() ?? [];
        Log::info('knowledge.chat_stage', ['request_id' => $request->attributes->get('request_id'),
            'stage' => 'authorization_and_history', 'latency_ms' => $this->elapsed($started)]);

        return [$workspace, $data, $conversation, $generations, $history];
    }

    public function store(Request $request, AiService $ai, WorkspaceUsage $usage): JsonResponse
    {
        [$workspace, $data, $conversation, $generations, $history] = $this->prepare($request, false);
        $usage->reserve($workspace);
        $start = hrtime(true);
        try {
            $answer = $ai->chat($workspace->indexOwner(), $data['document_ids'], $data['question'], $data['model'] ?? null, $history);
        } catch (RequestException $error) {
            $usage->record($workspace, $this->elapsed($start), null);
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

        return response()->json($this->saveTurn($workspace, $data, $conversation, $answer, $generations));
    }

    public function stream(Request $request, AiService $ai, WorkspaceUsage $usage): StreamedResponse
    {
        [$workspace, $data, $conversation, $generations, $history] = $this->prepare($request, true);
        $key = hash('sha256', json_encode([$workspace->userId, $workspace->indexOwner(), $data], JSON_THROW_ON_ERROR));
        $credential = $request->user()->currentAccessToken();
        $policy = fn () => $workspace->organizationId === null ? null
            : Organization::query()->find($workspace->organizationId, ['allows_provider_processing', 'provider_model'])?->getAttributes();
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

        return response()->stream(function () use ($workspace, $data, $conversation, $history, $key, $ai, $usage, $authorize, $generations, $requestId) {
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
            $lock = Cache::lock('chat-turn:'.$key, 190);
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
                    $emit(['type' => 'final', 'answer' => [
                        'conversation_id' => $thread->id, 'assistant_message_id' => $saved->id,
                        'answer' => $saved->content, 'sources' => $saved->sources, 'model' => $saved->model,
                    ]]);
                    $outcome = connection_aborted() ? 'client_disconnect' : 'replayed';

                    return;
                }
                $usage->reserve($workspace);
                $reserved = true;
                $emit(['type' => 'status', 'stage' => 'retrieving']);
                if (connection_aborted()) {
                    $outcome = 'client_disconnect';

                    return;
                }
                $phase = 'reading_upstream';
                foreach ($ai->streamChat($workspace->indexOwner(), $data['document_ids'], $data['question'], $data['model'] ?? null, $history) as $event) {
                    if (connection_aborted()) {
                        $outcome = 'client_disconnect';

                        return;
                    }
                    if ($event['type'] !== 'heartbeat') {
                        $phase = 'reauthorization';
                        $authorize();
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
                        $event['answer'] = $this->saveTurn($workspace, $data, $conversation, $answer, $generations, $key);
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
                $status = $error instanceof HttpExceptionInterface ? $error->getStatusCode() : 503;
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

    private function saveTurn(Workspace $workspace, array $data, ?Conversation $conversation, array $answer, array $generations, ?string $key = null): array
    {
        unset($answer['configured_model']);
        $started = hrtime(true);
        $conversation = DB::transaction(function () use ($conversation, $workspace, $data, &$answer, $key, $generations) {
            $workspace->authorize(lock: true);
            if ($conversation !== null) {
                Conversation::whereKey($conversation->id)->lockForUpdate()->firstOrFail();
            }
            if ($workspace->organizationId !== null) {
                $prior = [];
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
                ->orderBy('id')->lockForUpdate()->get(['id', 'name', 'index_generation']);
            abort_unless($documents->pluck('index_generation', 'id')->all() === $generations, 409, 'The selected documents changed. Try again.');
            $names = $documents->pluck('name', 'id');
            foreach ($answer['sources'] as &$source) {
                $source['name'] = $names->get((int) $source['document_id']);
            }
            unset($source);
            $conversation ??= Conversation::create([
                'user_id' => $workspace->userId, 'organization_id' => $workspace->organizationId,
                'title' => Str::limit($data['question'], 100),
                'tracks_access' => $workspace->organizationId !== null,
            ]);
            $contextDocuments = $answer['model'] === 'local-router' ? [] : $data['document_ids'];
            if ($workspace->organizationId !== null && $contextDocuments) {
                DB::table('conversation_documents')->insertOrIgnore(array_map(
                    fn ($document) => ['conversation_id' => $conversation->id, 'document_id' => $document],
                    $contextDocuments,
                ));
            }
            $conversation->messages()->create([
                'role' => 'user',
                'content' => $data['question'],
                'context_document_ids' => $contextDocuments,
            ]);
            $message = $conversation->messages()->create([
                'role' => 'assistant', 'content' => $answer['answer'], 'sources' => $answer['sources'], 'model' => $answer['model'],
                ...($key === null ? [] : ['client_turn_key' => $key]),
            ]);
            $answer['assistant_message_id'] = $message->id;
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
