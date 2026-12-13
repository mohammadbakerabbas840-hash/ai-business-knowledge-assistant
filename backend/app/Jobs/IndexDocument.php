<?php

namespace App\Jobs;

use App\Models\Document;
use App\Services\AiService;
use App\Services\DocumentStorageException;
use App\Services\WorkspaceNotifications;
use Illuminate\Contracts\Queue\ShouldQueue;
use Illuminate\Database\Eloquent\ModelNotFoundException;
use Illuminate\Foundation\Queue\Queueable;
use Illuminate\Http\Client\ConnectionException;
use Illuminate\Http\Client\RequestException;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Log;
use RuntimeException;
use Throwable;

class IndexDocument implements ShouldQueue
{
    use Queueable;

    public int $tries = 1;

    public int $timeout = 330;

    public int $generation = 0;

    private const INVALID_RESULT = 'Invalid indexing result.';

    public function __construct(public int $documentId, int $generation = 0)
    {
        $this->generation = $generation;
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
            $result = $ai->ingest($document);
            if (! is_int($result['chunks'] ?? null) || $result['chunks'] < 1 || $result['chunks'] > 500) {
                throw new RuntimeException(self::INVALID_RESULT);
            }
            $this->publishIndex($document, $result['chunks']);
        } catch (Throwable $error) {
            $this->failed($error);
            Log::warning('knowledge.index_failed', [
                'document_id' => $this->documentId,
                'exception' => $error::class,
                'failure' => $this->failureCode($error),
                'upstream_status' => $error instanceof RequestException ? $error->response->status() : null,
            ]);
            throw new RuntimeException('Document indexing failed.');
        }
    }

    private function publishIndex(Document $document, int $chunks): void
    {
        DB::transaction(function () use ($document, $chunks) {
            try {
                $versions = $document->lockFamily();
            } catch (ModelNotFoundException) {
                return;
            }
            $indexed = $versions->firstWhere('id', $document->id);
            if ($indexed?->status !== 'processing' || $indexed->index_generation !== $this->generation) {
                return;
            }
            if ($indexed->chunks === 0 && $indexed->publication_state === 'published') {
                if ($indexed->expires_on !== null && $indexed->expires_on->toDateString() < now()->toDateString()) {
                    $indexed->publication_state = 'draft';
                } else {
                    $indexed->archivePredecessor($versions);
                }
            }
            $indexed->update(['status' => 'ready', 'chunks' => $chunks, 'index_started_at' => null]);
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
        $detail = $exception instanceof DocumentStorageException ? $exception->getMessage() : match ($this->failureCode($exception)) {
            'processing_forbidden' => 'This workspace has not enabled provider processing.',
            'document_parse_failed' => 'The document could not be parsed. Check its format and try again.',
            'embedding_failed' => 'The embedding provider could not index this document. Try again later.',
            'index_unavailable' => 'The document index is temporarily unavailable. Try again later.',
            'invalid_index_result' => self::INVALID_RESULT,
            default => 'Indexing failed. Check the AI service configuration and document format, then retry.',
        };
        DB::transaction(function () use ($detail) {
            $document = Document::whereKey($this->documentId)->where('index_generation', $this->generation)
                ->whereIn('status', ['pending', 'processing'])->lockForUpdate()->first();
            if ($document === null) {
                return;
            }
            $document->update([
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
            if (in_array($reason, ['document_parse_failed', 'embedding_failed', 'index_unavailable'], true)) {
                return $reason;
            }

            return match ($error->response->status()) {
                403 => 'processing_forbidden',
                422 => 'document_parse_failed',
                default => 'unexpected',
            };
        }
        if ($error instanceof ConnectionException) {
            return 'index_unavailable';
        }

        return $error?->getMessage() === self::INVALID_RESULT ? 'invalid_index_result' : 'unexpected';
    }
}
