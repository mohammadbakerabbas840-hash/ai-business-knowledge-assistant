<?php

namespace App\Jobs;

use App\Models\Document;
use App\Services\AiService;
use App\Services\WorkspaceNotifications;
use Illuminate\Contracts\Queue\ShouldQueue;
use Illuminate\Database\Eloquent\ModelNotFoundException;
use Illuminate\Foundation\Queue\Queueable;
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
                throw new RuntimeException('Invalid indexing result.');
            }
            $this->publishIndex($document, $result['chunks']);
        } catch (Throwable $error) {
            $this->failed($error);
            Log::warning('knowledge.index_failed', [
                'document_id' => $this->documentId,
                'exception' => $error::class,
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
        $detail = $exception instanceof RequestException && $exception->response->status() === 422
            ? $exception->response->json('detail') : null;
        if ($exception instanceof RequestException && $exception->response->status() === 403) {
            $detail = 'This workspace has not enabled provider processing.';
        }
        DB::transaction(function () use ($detail) {
            $document = Document::whereKey($this->documentId)->where('index_generation', $this->generation)
                ->whereIn('status', ['pending', 'processing'])->lockForUpdate()->first();
            if ($document === null) {
                return;
            }
            $document->update([
                'status' => 'failed',
                'error' => is_string($detail) ? $detail : 'Indexing failed. Check the AI service configuration and document format, then retry.',
                'index_started_at' => null,
            ]);
            app(WorkspaceNotifications::class)->document($document, 'document_index_failed');
        }, attempts: 3);
    }
}
