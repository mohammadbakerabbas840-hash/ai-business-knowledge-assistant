<?php

namespace App\Jobs;

use App\Models\Document;
use App\Services\AiService;
use App\Services\DocumentStorageException;
use App\Services\Workspace;
use App\Services\WorkspaceNotifications;
use Illuminate\Contracts\Queue\ShouldQueue;
use Illuminate\Database\Eloquent\ModelNotFoundException;
use Illuminate\Foundation\Queue\Queueable;
use Illuminate\Http\Client\ConnectionException;
use Illuminate\Http\Client\RequestException;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Log;
use RuntimeException;
use Symfony\Component\HttpKernel\Exception\HttpExceptionInterface;
use Throwable;

class IndexDocument implements ShouldQueue
{
    use Queueable;

    public int $tries = 1;

    public int $timeout = 330;

    public int $generation = 0;

    public ?int $actorId = null;

    public bool $qualificationReindex = false;

    private const INVALID_RESULT = 'Invalid indexing result.';

    public function __construct(public int $documentId, int $generation = 0, ?int $actorId = null, bool $qualificationReindex = false)
    {
        $this->generation = $generation;
        $this->actorId = $actorId;
        $this->qualificationReindex = $qualificationReindex;
    }

    public function handle(AiService $ai): void
    {
        $attempt = Document::whereKey($this->documentId)->where('index_generation', $this->generation);
        $claimed = (clone $attempt)->where('status', 'pending')
            ->update(['status' => 'processing', 'error' => null, 'index_started_at' => now()]);
        if ($claimed !== 1) {
            return;
        }
        $document = $attempt->where('status', 'processing')->first();
        if ($document === null) {
            return;
        }
        try {
            $workspace = new Workspace($this->actorId ?? $document->user_id, $document->organization_id);
            $workspace->authorize(write: true);
            abort_unless($workspace->documents()->whereKey($document->id)->exists(), 404);
            $result = $ai->ingest($document, $this->actorId, $this->qualificationReindex);
            if (! is_int($result['chunks'] ?? null) || $result['chunks'] < 1 || $result['chunks'] > 500) {
                throw new RuntimeException(self::INVALID_RESULT);
            }
            $this->publishIndex($document, $workspace, $result);
        } catch (Throwable $error) {
            // AiService records detections against the exact original, even after a retry.
            if ($this->failureCode($error) !== 'malware_detected') {
                $this->failed($error);
            }
            Log::warning('knowledge.index_failed', [
                'document_id' => $this->documentId,
                'exception' => $error::class,
                'failure' => $this->failureCode($error),
                'upstream_status' => $error instanceof RequestException ? $error->response->status() : null,
            ]);
            throw new RuntimeException('Document indexing failed.');
        }
    }

    /** @param array{chunks:int, screening:array, sha256:string} $result */
    private function publishIndex(Document $document, Workspace $workspace, array $result): void
    {
        DB::transaction(function () use ($document, $workspace, $result) {
            try {
                $versions = $document->lockFamily();
            } catch (ModelNotFoundException) {
                return;
            }
            $indexed = $versions->firstWhere('id', $document->id);
            if ($indexed?->status !== 'processing' || $indexed->index_generation !== $this->generation) {
                return;
            }
            abort_unless($indexed->version_number === $document->version_number
                && $indexed->sha256 === $document->sha256 && $indexed->path === $document->path
                && $indexed->storage_disk === $document->storage_disk, 409);
            $workspace->authorize(write: true);
            abort_unless($workspace->documents()->whereKey($indexed->id)->exists(), 404);
            if ($indexed->chunks === 0 && $indexed->publication_state === 'published') {
                if ($indexed->expires_on !== null && $indexed->expires_on->toDateString() < now()->toDateString()) {
                    $indexed->publication_state = 'draft';
                } else {
                    $indexed->archivePredecessor($versions);
                }
            }
            $indexed->update([...$result['screening'], 'sha256' => $result['sha256'],
                'status' => 'ready', 'chunks' => $result['chunks'], 'index_started_at' => null]);
            $action = match (true) {
                $this->generation > 0 => 'document_retry_completed',
                $indexed->supersedes_id !== null => 'document_version_indexed',
                default => 'document_indexed',
            };
            app(WorkspaceNotifications::class)->document($indexed, $action);
        }, attempts: 3);
    }

    public function failed(?Throwable $exception): void
    {
        $reason = $this->failureCode($exception);
        $detail = $exception instanceof DocumentStorageException ? $exception->getMessage() : match ($reason) {
            'processing_forbidden' => 'This workspace has not enabled provider processing.',
            'index_actor_forbidden' => 'The user who requested indexing no longer has access.',
            'provider_budget_exceeded' => 'The workspace reached its external AI budget.',
            'provider_budget_configuration' => 'The external AI budget could not be verified. Try again later.',
            'document_parse_failed' => 'The document could not be parsed. Check its format and try again.',
            'malware_detected' => 'This document was rejected by malware screening.',
            'scanner_unavailable', 'invalid_screening' => 'Malware screening could not complete. Retry when the scanner is available.',
            'embedding_failed' => 'The embedding provider could not index this document. Try again later.',
            'index_unavailable' => 'The document index is temporarily unavailable. Try again later.',
            'invalid_index_result' => self::INVALID_RESULT,
            default => 'Indexing failed. Check the AI service configuration and document format, then retry.',
        };
        DB::transaction(function () use ($detail, $reason) {
            $document = Document::whereKey($this->documentId)->where('index_generation', $this->generation)
                ->whereIn('status', ['pending', 'processing'])->lockForUpdate()->first();
            if ($document === null) {
                return;
            }
            $screening = match ($reason) {
                'malware_detected' => Document::resetScreening('infected'),
                'scanner_unavailable', 'invalid_screening' => Document::resetScreening('scanner_failed'),
                default => Document::resetScreening('unverified'),
            };
            $document->update([
                ...$screening,
                'status' => 'failed',
                'error' => $detail,
                'index_started_at' => null,
            ]);
            app(WorkspaceNotifications::class)->document($document, 'document_index_failed');
        }, attempts: 3);
    }

    private function failureCode(?Throwable $error): string
    {
        if ($error instanceof DocumentStorageException) {
            return $error->reason;
        }
        if ($error instanceof RequestException) {
            $reason = $error->response->header('X-Index-Error');
            if (in_array($reason, ['document_parse_failed', 'embedding_failed', 'index_unavailable',
                'provider_budget_exceeded', 'provider_budget_configuration', 'malware_detected', 'scanner_unavailable'], true)) {
                return $reason;
            }

            return match ($error->response->status()) {
                403 => 'processing_forbidden',
                422 => 'document_parse_failed',
                default => 'unexpected',
            };
        }
        if ($error?->getMessage() === 'Invalid document screening verdict.') {
            return 'invalid_screening';
        }
        if ($error instanceof ConnectionException) {
            return 'index_unavailable';
        }
        if ($error instanceof HttpExceptionInterface && in_array($error->getStatusCode(), [403, 404], true)) {
            return 'index_actor_forbidden';
        }

        return $error?->getMessage() === self::INVALID_RESULT ? 'invalid_index_result' : 'unexpected';
    }
}
