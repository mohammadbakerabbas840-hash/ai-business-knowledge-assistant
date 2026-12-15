<?php

namespace App\Services;

use App\Models\BusinessReport;
use App\Models\Document;
use App\Models\Organization;
use App\Models\User;
use Generator;
use GuzzleHttp\Psr7\Exception\TimeoutException;
use GuzzleHttp\Psr7\Utils;
use Illuminate\Http\Client\PendingRequest;
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Facades\Log;
use Illuminate\Support\Facades\Validator;
use Illuminate\Support\Str;
use RuntimeException;

class AiService
{
    public const DOCX = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document';

    public const LOCAL_MODEL = 'local-excerpts';

    public const PROTOCOL = '1';

    private function client(bool $sendProtocol = true): PendingRequest
    {
        $url = config('ai.url');
        $parts = is_string($url) ? parse_url($url) : false;
        if (! is_array($parts) || ! in_array($parts['scheme'] ?? '', ['http', 'https'], true)
            || empty($parts['host']) || ! in_array($parts['path'] ?? '', ['', '/'], true)
            || array_intersect_key($parts, array_flip(['user', 'pass', 'query', 'fragment'])) !== []
            || filter_var($url, FILTER_VALIDATE_URL) === false) {
            throw new RuntimeException('The AI service URL must be an HTTP or HTTPS origin.');
        }

        return Http::baseUrl(rtrim($url, '/'))->acceptJson()->withoutRedirecting()
            ->withHeaders([
                'X-Service-Token' => config('ai.token'),
                'X-Request-Id' => request()->attributes->get('request_id') ?? (string) Str::uuid(),
                ...($sendProtocol ? ['X-Knowledge-Protocol' => self::PROTOCOL] : []),
            ])
            ->connectTimeout(5)->timeout(300);
    }

    public function isReady(): bool
    {
        $response = $this->client()->connectTimeout(2)->timeout(4)->get('/ready');
        $protocol = $response->header('X-Knowledge-Protocol');

        return $response->successful() && $response->json('status') === 'ready'
            && ($protocol === '' || $protocol === self::PROTOCOL);
    }

    public function release(): array
    {
        $response = $this->client(sendProtocol: false)->connectTimeout(2)->timeout(4)->get('/version');

        return $response->successful() ? $response->json() : [];
    }

    /** @param list<string> $documentIds */
    public function indexStatus(string $owner, array $documentIds): array
    {
        $documents = $this->client()->timeout(10)->post('/index/status', [
            'owner_id' => $owner, 'document_ids' => $documentIds,
        ])->throw()->json('documents');
        if (! is_array($documents)) {
            throw new RuntimeException('Invalid index status response.');
        }

        return $documents;
    }

    public function renderReport(BusinessReport $draft): string
    {
        $response = $this->client()->timeout(12)->post('/reports/docx', [
            'title' => $draft->title, 'body' => $draft->body,
            'edited' => $draft->edited_at !== null, 'sources' => $draft->sources,
        ])->throw();
        $content = $response->body();
        abort_unless(str_starts_with($response->header('Content-Type'), self::DOCX)
            && strlen($content) <= 1_000_000 && str_starts_with($content, "PK\x03\x04"), 502);

        return $content;
    }

    public function ingest(Document $document, ?int $actor = null, bool $qualificationReindex = false): array
    {
        $stream = app(DocumentStorage::class)->verifiedRead($document);
        try {
            $owner = Workspace::indexNamespace($document->user_id, $document->organization_id);
            $policy = $this->attestQualification(fn () => $this->providerPolicy($owner, $qualificationReindex ? $actor : null, [$document->id]));
            if (isset($policy['X-Qualification-Scope'])) {
                $policy['X-Qualification-Reindex'] = 'true';
            }
            if ($actor === null) {
                $policy['X-Allow-Provider'] = 'false';
                if (isset($policy['X-Personal-Provider-Consent'])) {
                    $policy['X-Personal-Provider-Consent'] = 'false';
                }
            }

            return $this->client()->withHeaders($policy)->attach('file', $stream, $document->name)
                ->post('/documents', [
                    'owner_id' => $owner, 'document_id' => (string) $document->id,
                    'generation' => (string) $document->index_generation,
                ])
                ->throw()->json();
        } finally {
            if (is_resource($stream)) {
                fclose($stream);
            }
        }
    }

    public function analyzeSpreadsheet(Document $document, array $options): array
    {
        $stream = app(DocumentStorage::class)->verifiedRead($document);
        try {
            $result = $this->client()->timeout(55)->attach('file', $stream, $document->name)
                ->post('/spreadsheet-analysis', array_filter($options, fn ($value) => $value !== null))->throw()->json();
            abort_unless(is_array($result) && isset($result['sheet'], $result['columns'], $result['rows']), 502);

            return $result;
        } finally {
            if (is_resource($stream)) {
                fclose($stream);
            }
        }
    }

    public function providerPolicy(string $owner, ?int $actor = null, array $documents = [], ?string $model = null): array
    {
        $organization = str_starts_with($owner, 'org-');
        $policy = $organization
            ? Organization::query()->find(substr($owner, 4), ['allows_provider_processing', 'provider_model', 'provider_daily_budget_microusd', 'provider_allowed_models', 'daily_chat_limit'])
            : User::query()->find($owner, ['allows_provider_processing', 'provider_daily_budget_microusd']);
        $headers = ['X-Allow-Provider' => $policy?->allows_provider_processing ? 'true' : 'false'];
        if (! $organization) {
            $headers['X-Personal-Provider-Consent'] = $headers['X-Allow-Provider'];
        }
        if ($organization && $policy?->provider_model !== null) {
            $headers['X-Required-Model'] = $policy->provider_model;
        }
        if ($organization && $policy?->provider_allowed_models) {
            $headers['X-Allowed-Models'] = implode(',', $policy->provider_allowed_models);
        }
        if ($policy?->provider_daily_budget_microusd !== null) {
            $headers['X-Provider-Daily-Budget'] = (string) $policy->provider_daily_budget_microusd;
        }

        $qualification = app(ProviderQualification::class);
        if ($qualification->enabled()) {
            $scope = $qualification->scope();
            $allowed = $policy?->provider_allowed_models ?? [];
            sort($allowed, SORT_STRING);
            $qualified = $owner === 'org-'.$scope['organization'] && (string) $actor === $scope['operator']
                && $policy?->allows_provider_processing && $policy->provider_model === null && $allowed === $scope['models']
                && (int) $policy->daily_chat_limit === 4 && (int) $policy->provider_daily_budget_microusd === 30000
                && ($model === null || in_array($model, $scope['models'], true))
                && ($documents === [] || array_map('strval', $documents) === [$scope['document']]);
            if ($qualified) {
                $workspace = new Workspace($actor, $scope['organization']);
                $workspace->authorize();
                $qualified = $documents === [] || $workspace->documents()->whereKey($scope['document'])
                    ->where('sha256', $scope['sha256'])->exists();
            }

            return $qualified ? [
                ...$headers, 'X-Qualification-Scope' => $qualification->fingerprint($scope),
                'X-Qualification-Operator' => $scope['operator'],
            ] : ['X-Allow-Provider' => 'false', 'X-Personal-Provider-Consent' => 'false'];
        }

        return $headers;
    }

    public function qualificationStatus(): array
    {
        $qualification = app(ProviderQualification::class);
        $status = $this->client()->timeout(5)->get('/qualification')->throw()->json();
        abort_unless(is_array($status) && ($status['scope'] ?? null) === $qualification->fingerprint($qualification->scope()), 503);

        return $status;
    }

    private function attestQualification(callable $currentPolicy): array
    {
        $policy = $currentPolicy();
        if (isset($policy['X-Qualification-Scope'])) {
            $this->qualificationStatus();
            abort_unless($policy === $currentPolicy(), 409);
        }

        return $policy;
    }

    public function models(): array
    {
        return $this->client()->timeout(10)->get('/models')->throw()->json();
    }

    public function remove(Document $document): void
    {
        $owner = Workspace::indexNamespace($document->user_id, $document->organization_id);
        $this->client()->timeout(15)->delete('/documents/'.$owner.'/'.$document->id)->throw();
    }

    public function compare(string $owner, array $ids): array
    {
        $requested = array_map('strval', $ids);
        $payload = $this->client()->timeout(15)->post('/compare', [
            'owner_id' => $owner, 'document_ids' => $requested,
        ])->throw()->json();
        abort_unless(is_array($payload), 502);
        $validator = Validator::make($payload, [
            'baseline_id' => ['required', 'integer'],
            'comparisons' => ['required', 'array', 'list', 'size:'.(count($ids) - 1)],
            'comparisons.*' => ['required', 'array:document_id,counts,changes,omitted_changes'],
            'comparisons.*.document_id' => ['required', 'integer'],
            'comparisons.*.counts' => ['required', 'array:added,removed,modified'],
            'comparisons.*.counts.*' => ['required', 'integer', 'min:0', 'max:1000'],
            'comparisons.*.omitted_changes' => ['required', 'integer', 'min:0', 'max:1000'],
            'comparisons.*.changes' => ['present', 'array', 'list', 'max:24'],
            'comparisons.*.changes.*' => ['required', 'array:kind,before,after,before_count,after_count,numeric_change'],
            'comparisons.*.changes.*.kind' => ['required', 'in:added,removed,modified'],
            'comparisons.*.changes.*.numeric_change' => ['present', 'nullable', 'array:before,after,delta'],
        ]);
        foreach (['before', 'after'] as $side) {
            $prefix = 'comparisons.*.changes.*.'.$side;
            $validator->addRules([
                $prefix => ['present', 'array', 'list', 'max:2'],
                $prefix.'_count' => ['required', 'integer', 'min:0', 'max:500'],
                $prefix.'.*' => ['required', 'array:location,position,text,truncated'],
                $prefix.'.*.location' => ['required', 'string', 'max:255'],
                $prefix.'.*.position' => ['required', 'integer', 'min:1', 'max:500'],
                $prefix.'.*.text' => ['required', 'string', 'max:900'],
                $prefix.'.*.truncated' => ['required', 'boolean'],
            ]);
        }
        abort_if($validator->fails(), 502);
        $ordered = [(string) $payload['baseline_id'], ...array_map(
            fn (array $comparison) => (string) $comparison['document_id'], $payload['comparisons'],
        )];
        abort_unless($ordered === $requested, 502);
        foreach ($payload['comparisons'] as $comparison) {
            abort_unless(count($comparison['counts']) === 3, 502);
            foreach ($comparison['changes'] as $change) {
                if ($change['numeric_change'] !== null) {
                    foreach (['before', 'after', 'delta'] as $field) {
                        $value = $change['numeric_change'][$field] ?? null;
                        abort_unless(is_string($value) && preg_match('/^[+-]?\d{1,20}(?:[.٫]\d{1,9})?$/u', $value), 502);
                    }
                }
            }
        }

        return ['baseline_id' => $payload['baseline_id'], 'comparisons' => $payload['comparisons']];
    }

    public function preview(string $owner, int $document, array $options): array
    {
        $payload = $this->client()->timeout(10)->post('/preview', [
            ...$options, 'owner_id' => $owner, 'document_id' => (string) $document,
        ])->throw()->json();
        abort_unless(is_array($payload), 502);

        $validator = Validator::make($payload, [
            'offset' => ['required', 'integer', 'min:0', 'max:10000'],
            'has_more' => ['required', 'boolean'],
            'matched_position' => ['present', 'nullable', 'integer', 'min:0', 'max:10000'],
            'passages' => ['present', 'array', 'list', 'max:8'],
            'passages.*' => ['required', 'array:position,location,text'],
            'passages.*.position' => ['required', 'integer', 'min:0', 'max:10000', 'distinct'],
            'passages.*.location' => ['required', 'string', 'max:255'],
            'passages.*.text' => ['required', 'string', 'max:4096'],
        ]);
        abort_if($validator->fails(), 502);

        return $validator->validated();
    }

    public function searchPassages(string $owner, array $ids, array $options): array
    {
        $payload = $this->client()->withHeaders($this->providerPolicy($owner))->timeout(45)
            ->post('/search/passages', [
                ...$options, 'owner_id' => $owner, 'document_ids' => array_map('strval', $ids),
            ])->throw()->json();
        abort_unless(is_array($payload), 502);
        $validator = Validator::make($payload, [
            'has_more' => ['required', 'boolean'],
            'passages' => ['present', 'array', 'list', 'max:10'],
            'passages.*' => ['required', 'array:document_id,position,location,text'],
            'passages.*.document_id' => ['required', 'integer', 'in:'.implode(',', $ids)],
            'passages.*.position' => ['required', 'integer', 'min:0', 'max:499'],
            'passages.*.location' => ['required', 'string', 'max:255'],
            'passages.*.text' => ['required', 'string', 'max:4096'],
        ]);
        abort_if($validator->fails(), 502);

        return $validator->validated();
    }

    public function chat(string $owner, array $documentIds, string $question, ?string $model = null, array $history = [], ?int $actor = null): array
    {
        $policy = $this->attestQualification(fn () => $this->providerPolicy($owner, $actor, $documentIds, $model));
        $payload = $this->client()->withHeaders($policy)->timeout(165)->post('/chat', [
            'owner_id' => $owner,
            'document_ids' => array_map('strval', $documentIds),
            'question' => $question,
            'model' => $model,
            'history' => $history,
        ])->throw()->json();

        return $this->validateAnswer($payload, $documentIds);
    }

    public function streamChat(string $owner, array $documentIds, string $question, ?string $model, array $history, ?int $actor = null): Generator
    {
        $policy = $this->attestQualification(fn () => $this->providerPolicy($owner, $actor, $documentIds, $model));
        $response = $this->client()->withHeaders($policy)
            ->accept('application/x-ndjson')->withOptions(['stream' => true, 'read_timeout' => 150])
            ->timeout(165)->post('/chat/stream', [
                'owner_id' => $owner,
                'document_ids' => array_map('strval', $documentIds),
                'question' => $question,
                'model' => $model,
                'history' => $history,
            ]);
        $body = $response->toPsrResponse()->getBody();
        $deadline = hrtime(true) + 165_000_000_000;
        try {
            Log::info('knowledge.chat_upstream', [
                'request_id' => request()->attributes->get('request_id'),
                'status' => $response->status(),
            ]);
            abort_if($response->failed(), in_array($response->status(), [403, 422, 504], true) ? $response->status() : 503);
            abort_unless(str_starts_with($response->header('Content-Type'), 'application/x-ndjson'), 502);
            $dataEvents = 0;
            for ($count = 0; $count < 1024 && ! $body->eof(); $count++) {
                abort_if(hrtime(true) >= $deadline, 504);
                $line = Utils::readLine($body, 131_072);
                if ($line === '') {
                    break;
                }
                abort_unless(str_ends_with($line, "\n"), 502, 'incomplete_upstream_frame');
                $event = json_decode($line, true);
                abort_unless(is_array($event), 502);
                if (($event['type'] ?? null) !== 'heartbeat') {
                    abort_if(++$dataEvents > 64, 502);
                }
                switch ($event['type'] ?? null) {
                    case 'heartbeat':
                        yield ['type' => 'heartbeat'];
                        break;
                    case 'status':
                        abort_unless(in_array($event['stage'] ?? null, ['generating', 'verifying'], true), 502);
                        yield ['type' => 'status', 'stage' => $event['stage']];
                        break;
                    case 'claim':
                        abort_unless(is_string($event['text'] ?? null) && mb_strlen($event['text']) <= 1100, 502);
                        yield ['type' => 'claim', 'text' => $event['text']];
                        break;
                    case 'final':
                        unset($event['type']);
                        yield ['type' => 'final', 'answer' => $this->validateAnswer($event, $documentIds)];

                        return;
                    case 'error':
                        $status = $event['status'] ?? null;
                        $code = $event['code'] ?? null;
                        if ($status === 409 && $code === 'document_index_missing') {
                            $missing = $event['document_ids'] ?? null;
                            abort_unless(is_array($missing) && array_is_list($missing) && $missing !== []
                                && count($missing) <= count($documentIds)
                                && array_all($missing, fn ($id) => is_string($id) && in_array($id, array_map('strval', $documentIds), true)), 502);
                            yield ['type' => 'error', 'status' => 409, 'code' => $code, 'document_ids' => $missing];

                            return;
                        }
                        if (in_array($status, [422, 502], true) && in_array($code, [
                            'provider_credentials', 'provider_model_unavailable', 'provider_quota', 'provider_connection',
                        ], true)) {
                            yield ['type' => 'error', 'status' => $status, 'code' => $code];

                            return;
                        }
                        if ($status === 503 && $code === 'index_unavailable') {
                            yield ['type' => 'error', 'status' => 503, 'code' => $code];

                            return;
                        }
                        if (in_array([$status, $code], [[429, 'provider_budget_exceeded'], [503, 'provider_budget_configuration']], true)) {
                            yield ['type' => 'error', 'status' => $status, 'code' => $code];

                            return;
                        }
                        abort(in_array($status, [403, 422, 504], true) ? $status : 502);
                    default:
                        abort(502);
                }
            }
            abort(502, 'upstream_final_missing');
        } catch (TimeoutException) {
            abort(504, 'upstream_read_timeout');
        } finally {
            $body->close();
        }
    }

    private function validateAnswer(mixed $payload, array $documentIds): array
    {
        abort_unless(is_array($payload), 502);
        $validator = Validator::make($payload, [
            'answer' => ['required', 'string', 'max:16000'],
            'model' => ['required', 'string', 'max:100'],
            'configured_model' => ['sometimes', 'string', 'max:100'],
            'sources' => ['present', 'array', 'list', 'max:20'],
            'sources.*' => ['required', 'array'],
            'sources.*.id' => ['required', 'integer', 'min:1', 'max:20', 'distinct'],
            'sources.*.document_id' => ['required', 'integer', 'in:'.implode(',', $documentIds)],
            'sources.*.location' => ['required', 'string', 'max:255'],
            'sources.*.excerpt' => ['required', 'string', 'max:4096'],
            'usage' => ['sometimes', 'array'],
            'usage.prompt_tokens' => ['sometimes', 'integer', 'min:0'],
            'usage.completion_tokens' => ['sometimes', 'integer', 'min:0'],
            'usage.total_tokens' => ['sometimes', 'integer', 'min:0'],
            'routing' => ['sometimes', 'array:intent,reason,outcome,latency_ms'],
            'routing.intent' => ['required_with:routing', 'in:conversation,knowledge,summarization,comparison,numerical,follow_up,ambiguous,outside_knowledge'],
            'routing.reason' => ['required_with:routing', 'string', 'max:60', 'regex:/^[a-z_]+$/'],
            'routing.outcome' => ['required_with:routing', 'in:answered,clarification,documents_required,insufficient_evidence'],
            'routing.latency_ms' => ['required_with:routing', 'numeric', 'min:0', 'max:10000'],
        ]);
        abort_if($validator->fails(), 502);
        $sources = array_map(fn (array $source) => [
            'id' => (int) $source['id'],
            'document_id' => (string) $source['document_id'],
            'location' => $source['location'],
            'excerpt' => $source['excerpt'],
        ], $payload['sources']);

        return [
            'answer' => $payload['answer'],
            'model' => $payload['model'],
            ...isset($payload['configured_model']) ? ['configured_model' => $payload['configured_model']] : [],
            'sources' => $sources,
            'usage' => (object) array_intersect_key($payload['usage'] ?? [], array_flip(['prompt_tokens', 'completion_tokens', 'total_tokens'])),
            ...isset($payload['routing']) ? ['routing' => $payload['routing']] : [],
        ];
    }
}
