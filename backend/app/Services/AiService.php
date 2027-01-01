<?php

namespace App\Services;

use App\Models\BusinessReport;
use App\Models\Document;
use App\Models\Organization;
use App\Models\User;
use DateTimeImmutable;
use Generator;
use GuzzleHttp\Psr7\Exception\TimeoutException;
use GuzzleHttp\Psr7\Utils;
use Illuminate\Http\Client\HttpClientException;
use Illuminate\Http\Client\PendingRequest;
use Illuminate\Http\Client\RequestException;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Facades\Log;
use Illuminate\Support\Facades\Validator;
use Illuminate\Support\Str;
use RuntimeException;

class AiService
{
    public const DOCX = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document';

    public const LOCAL_MODEL = 'local-excerpts';

    public const PROTOCOL = '2';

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

        $prefix = $sendProtocol && Document::requiresScreening() ? '/quarantine/v2' : '';

        return Http::baseUrl(rtrim($url, '/').$prefix)->acceptJson()->withoutRedirecting()
            ->withHeaders([
                'X-Service-Token' => config('ai.token'),
                'X-Request-Id' => request()->attributes->get('request_id') ?? (string) Str::uuid(),
                ...($sendProtocol ? [
                    'X-Knowledge-Protocol' => self::PROTOCOL,
                    'X-Quarantine-Contract' => json_encode(Document::screeningContract(), JSON_THROW_ON_ERROR),
                    'X-Expected-Revision' => (string) config('app.release_revision'),
                ] : []),
            ])
            ->connectTimeout(5)->timeout(300);
    }

    public function isReady(): bool
    {
        $response = $this->client()->connectTimeout(2)->timeout(4)->get('/ready');
        $protocol = $response->header('X-Knowledge-Protocol');

        return $response->successful() && $response->json('status') === 'ready'
            && $protocol === self::PROTOCOL && $this->matchesContract($response->json('quarantine'));
    }

    public function release(): array
    {
        $response = $this->client(sendProtocol: false)->connectTimeout(2)->timeout(4)->get('/version');

        $payload = $response->json();

        return $response->successful() && is_array($payload) ? $payload : [];
    }

    public function compatibleRelease(array $release): bool
    {
        $revision = config('app.release_revision');

        return ($release['protocol'] ?? null) === self::PROTOCOL
            && ($revision === null || $revision === '' || ($release['revision'] ?? null) === $revision)
            && $this->matchesContract($release['quarantine'] ?? null);
    }

    private function matchesContract(mixed $contract): bool
    {
        if (! is_array($contract)) {
            return false;
        }

        $local = Document::screeningContract();
        ksort($contract);
        ksort($local);

        return $contract === $local;
    }

    private function requireScreeningService(): void
    {
        if (Document::requiresScreening()) {
            abort_unless($this->compatibleRelease($this->release()), 503, 'Incompatible document screening service.');
        }
    }

    /** @param array<int, int|string> $ids */
    private function screeningSelection(string $owner, array $ids): array
    {
        if (! Document::requiresScreening() || $ids === []) {
            return [];
        }

        $documents = str_starts_with($owner, 'org-')
            ? Document::where('organization_id', substr($owner, 4))
            : Document::whereNull('organization_id')->where('user_id', $owner);
        $screened = $documents->whereIn('id', $ids)->screened()->get(['id', 'sha256', 'version_number', 'index_generation'])
            ->mapWithKeys(fn (Document $document): array => [$document->id => $document->sha256.':'.$document->version_number.':'.$document->index_generation]);

        return ['screening' => (object) $screened->all()];
    }

    public function indexStatus(string $owner, array $documentIds): array
    {
        $documents = $this->client()->timeout(10)->post('/index/status', [
            'owner_id' => $owner, 'document_ids' => $documentIds, ...$this->screeningSelection($owner, $documentIds),
        ])->throw()->json('documents');
        if (! is_array($documents)) {
            throw new RuntimeException('Invalid index status response.');
        }

        return $documents;
    }

    /** @param list<int> $ids */
    public function verifyScreenedIndex(Workspace $workspace, array $ids): void
    {
        if (! Document::requiresScreening() || $ids === []) {
            return;
        }
        foreach (array_chunk($ids, 100) as $batch) {
            try {
                $entries = $this->indexStatus($workspace->indexOwner(), array_map('strval', $batch));
            } catch (HttpClientException|RuntimeException) {
                abort(503);
            }
            abort_unless(array_diff($batch, array_keys($entries)) === [], 409, __('This original is quarantined pending malware screening.'));
        }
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
        $this->requireScreeningService();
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

            $hash = hash_init('sha256');
            hash_update_stream($hash, $stream);
            $digest = hash_final($hash);
            rewind($stream);
            $response = $this->client()->withHeaders($policy)->attach('file', $stream, $document->name)
                ->post('/documents', [
                    'owner_id' => $owner, 'document_id' => (string) $document->id,
                    'generation' => (string) $document->index_generation,
                    'version' => (string) $document->version_number,
                ])
                ->throw();
            $proof = $response->header('X-Document-Screening');
            $screening = $this->screeningVerdict($document, $owner, $digest, $proof);

            return ['chunks' => $response->json('chunks'), 'screening' => $screening, 'sha256' => $digest];
        } catch (RequestException $error) {
            if (isset($digest)) {
                $this->recordDetection($document, $digest, $error, indexing: true);
            }
            throw $error;
        } finally {
            if (is_resource($stream)) {
                fclose($stream);
            }
        }
    }

    /** @return array<string, int|string|DateTimeImmutable|null> */
    private function screeningVerdict(Document $document, string $owner, string $digest, string $proof): array
    {
        if ($proof === '' && ! Document::requiresScreening()) {
            return Document::resetScreening('unverified');
        }

        $receipt = strlen($proof) <= 500 ? json_decode($proof, true) : null;
        $timestamp = is_array($receipt) ? ($receipt['scanned_at'] ?? null) : null;
        $scannedAt = is_string($timestamp) && preg_match('/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$/D', $timestamp)
            ? DateTimeImmutable::createFromFormat(DATE_ATOM, $timestamp) : false;
        if (! is_array($receipt) || ($receipt['owner'] ?? null) !== $owner
            || ($receipt['document_id'] ?? null) !== (string) $document->id
            || ($receipt['sha256'] ?? null) !== $digest
            || ($receipt['generation'] ?? null) !== $document->index_generation
            || ($receipt['version'] ?? null) !== (int) $document->version_number
            || ($receipt['policy'] ?? null) !== Document::SCREENING_POLICY
            || $scannedAt === false || $scannedAt->format(DATE_ATOM) !== $timestamp || $scannedAt > now()
            || $scannedAt <= now()->subSeconds(config('ai.receipt_max_age'))
            || ! is_int($receipt['signature_at'] ?? null) || $receipt['signature_at'] > $scannedAt->getTimestamp()
            || $receipt['signature_at'] < $scannedAt->getTimestamp() - config('ai.signature_max_age')) {
            throw new RuntimeException('Invalid document screening verdict.');
        }

        return [
            'screening_state' => 'clean', 'screened_sha256' => $digest,
            'screened_generation' => $document->index_generation, 'screened_version' => (int) $document->version_number,
            'screened_at' => $scannedAt, 'screening_policy' => Document::SCREENING_POLICY,
            'screening_signature_at' => $receipt['signature_at'],
        ];
    }

    public function analyzeSpreadsheet(Document $document, array $options): array
    {
        $this->requireScreeningService();
        $stream = app(DocumentStorage::class)->verifiedRead($document);
        try {
            $digest = $document->sha256;
            if ($digest === null) {
                $hash = hash_init('sha256');
                hash_update_stream($hash, $stream);
                $digest = hash_final($hash);
                rewind($stream);
            }
            $result = $this->client()->timeout(55)->attach('file', $stream, $document->name)
                ->post('/spreadsheet-analysis', array_filter($options + [
                    'screening_identity' => json_encode([...$this->screeningIdentity($document), 'sha256' => $digest], JSON_THROW_ON_ERROR),
                ], fn ($value) => $value !== null))->throw()->json();
            abort_unless(is_array($result) && isset($result['sheet'], $result['columns'], $result['rows']), 502);

            return $result;
        } catch (RequestException $error) {
            $this->recordDetection($document, $digest, $error, indexing: false);
            throw $error;
        } finally {
            if (is_resource($stream)) {
                fclose($stream);
            }
        }
    }

    private function recordDetection(Document $source, string $digest, RequestException $error, bool $indexing): void
    {
        if ($error->response->status() !== 422 || $error->response->header('X-Index-Error') !== 'malware_detected') {
            return;
        }
        $pending = $error->response->header('X-Screening-Revoked') !== 'true';
        $infected = DB::transaction(function () use ($source, $digest, $pending, $indexing) {
            // A retry may have advanced the generation while the same bytes were being scanned.
            $record = Document::whereKey($source->id)->where('organization_id', $source->organization_id)
                ->where('user_id', $source->user_id)->where('version_number', $source->version_number)
                ->where('status', '!=', 'deleting')->lockForUpdate()->first();
            if ($record === null || ($record->sha256 !== null && $record->sha256 !== $digest)) {
                return null;
            }
            if ($record->sha256 === null && ($source->sha256 !== null || $record->path !== $source->path
                || $record->storage_disk !== $source->storage_disk || $record->index_generation !== $source->index_generation)) {
                return null;
            }
            $record->update([...Document::resetScreening('infected'), 'status' => 'failed',
                'sha256' => $digest, 'index_started_at' => null, 'screening_revocation_pending' => $pending,
                'error' => 'This document was rejected by malware screening.']);

            if ($indexing) {
                app(WorkspaceNotifications::class)->document($record, 'document_index_failed');
            }

            return $record;
        }, attempts: 3);
        if ($infected === null) {
            return;
        }
        if ($pending) {
            try {
                $this->revokeScreening($infected);
            } catch (HttpClientException|RuntimeException) {
                Log::warning('knowledge.screening_revocation_pending', ['document_id' => $source->id]);
            }
        }
    }

    private function screeningIdentity(Document $document): array
    {
        return ['owner_id' => Workspace::indexNamespace($document->user_id, $document->organization_id),
            'document_id' => (string) $document->id, 'sha256' => $document->sha256,
            'version' => (int) $document->version_number, 'generation' => $document->index_generation];
    }

    public function revokeScreening(Document $document): bool
    {
        $response = $this->client()->timeout(10)->post('/screening/revoke', $this->screeningIdentity($document))->throw();
        if ($response->status() !== 204) {
            throw new RuntimeException('Missing index revocation acknowledgement.');
        }

        return Document::whereKey($document->id)->where('organization_id', $document->organization_id)
            ->where('user_id', $document->user_id)->where('screening_state', 'infected')
            ->where('index_generation', $document->index_generation)->where('sha256', $document->sha256)
            ->where('version_number', $document->version_number)
            ->where('screening_revocation_pending', true)->update(['screening_revocation_pending' => false]) === 1;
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
            'owner_id' => $owner, 'document_ids' => $requested, ...$this->screeningSelection($owner, $ids),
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
            ...$options, 'owner_id' => $owner, 'document_id' => (string) $document, ...$this->screeningSelection($owner, [$document]),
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
                ...$options, 'owner_id' => $owner, 'document_ids' => array_map('strval', $ids), ...$this->screeningSelection($owner, $ids),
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
            ...$this->screeningSelection($owner, $documentIds),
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
                ...$this->screeningSelection($owner, $documentIds),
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
