<?php

use App\Models\Conversation;
use App\Models\Document;
use App\Services\AiService;
use App\Services\DocumentStorage;
use App\Services\DocumentStorageException;
use App\Services\ReviewActivity;
use App\Services\Workspace;
use App\Services\WorkspaceNotifications;
use Illuminate\Foundation\Inspiring;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Log;
use Illuminate\Support\Facades\Schedule;

Artisan::command('inspire', function () {
    $this->comment(Inspiring::quote());
})->purpose('Display an inspiring quote');

Artisan::command('conversations:prune {--apply : Delete the matching conversations}', function (): int {
    $days = (int) config('ai.conversation_retention_days');
    if ($days < 1 || $days > 3650) {
        $this->info('Conversation retention is disabled. Set a retention period of 1 to 3650 days.');

        return 0;
    }
    $cutoff = now()->subDays($days);
    $expired = Conversation::where('updated_at', '<', $cutoff);
    if (! $this->option('apply')) {
        $this->info($expired->count().' conversations eligible for deletion.');

        return 0;
    }
    $deleted = 0;
    $expired->select('id')->chunkById(250, function ($rows) use ($cutoff, &$deleted) {
        $deleted += Conversation::whereIn('id', $rows->pluck('id'))->where('updated_at', '<', $cutoff)->delete();
    });
    $this->info($deleted.' expired conversations deleted.');

    return 0;
})->purpose('Preview or prune inactive conversations according to configured retention');

if (config('ai.conversation_retention_days') > 0) {
    Schedule::command('conversations:prune --apply')->daily()->withoutOverlapping();
}

Artisan::command('documents:recover-indexing {--apply : Mark expired processing attempts as failed}', function (): int {
    $cutoff = now()->subMinutes(15);
    $expired = Document::where('status', 'processing')->where(fn ($query) => $query
        ->where('index_started_at', '<', $cutoff)
        ->orWhere(fn ($legacy) => $legacy->whereNull('index_started_at')->where('updated_at', '<', $cutoff)));
    $ids = (clone $expired)->orderBy('id')->limit(200)->pluck('id');
    if (! $this->option('apply')) {
        $this->info($ids->count().' indexing attempts eligible for recovery in this batch.');

        return 0;
    }
    $count = DB::transaction(function () use ($expired, $ids) {
        $documents = $expired->whereIn('id', $ids)->orderBy('id')->lockForUpdate()->get();
        foreach ($documents as $document) {
            $document->update(['status' => 'failed', 'index_started_at' => null,
                'error' => 'Indexing was interrupted. Retry the document to finish processing.']);
            app(WorkspaceNotifications::class)->document($document, 'document_index_failed');
        }

        return $documents->count();
    }, attempts: 3);
    if ($count > 0) {
        Log::warning('knowledge.index_recovered', ['document_count' => $count]);
    }
    $this->info($count.' interrupted indexing attempts marked failed.');

    return 0;
})->purpose('Recover interrupted indexing without publishing or requeueing documents');

Schedule::command('documents:recover-indexing --apply')->everyFiveMinutes()->withoutOverlapping(10);

Artisan::command('documents:audit-index {--after=0 : Start after this document ID}', function (AiService $ai): int {
    $cursor = filter_var($this->option('after'), FILTER_VALIDATE_INT, ['options' => ['min_range' => 0]]);
    if ($cursor === false) {
        $this->error('The starting document ID must be a nonnegative integer.');

        return 1;
    }
    $documents = Document::where('status', 'ready')->where('id', '>', $cursor)->orderBy('id')->limit(100)
        ->get(['id', 'user_id', 'organization_id', 'index_generation', 'chunks']);
    $mismatches = 0;
    $scopes = $documents->groupBy(fn (Document $document): string => Workspace::indexNamespace($document->user_id, $document->organization_id));
    foreach ($scopes as $owner => $group) {
        $remote = $ai->indexStatus((string) $owner, $group->map(fn (Document $document): string => (string) $document->id)->all());
        foreach ($group as $document) {
            $entry = $remote[$document->id] ?? null;
            if (($entry['generation'] ?? null) === $document->index_generation && ($entry['chunks'] ?? null) === $document->chunks) {
                continue;
            }
            $mismatches++;
            $this->warn('Index differs for document ID '.$document->id.'.');
        }
    }
    $this->info($documents->count().' checked, '.$mismatches.' mismatched. Last ID: '.($documents->last()?->id ?? $cursor).'.');

    return $mismatches > 0 ? 1 : 0;
})->purpose('Audit a bounded page of ready documents against the private vector index without changing either store');

Artisan::command('documents:copy-storage {--after=0} {--apply : Verify the copy and update the disk reference}', function (DocumentStorage $storage): int {
    $cursor = filter_var($this->option('after'), FILTER_VALIDATE_INT, ['options' => ['min_range' => 0]]);
    if ($cursor === false || $storage->configuredDisk() !== 's3') {
        $this->error('Set DOCUMENT_STORAGE_DISK=s3 and provide a nonnegative starting ID.');

        return 1;
    }
    $documents = Document::where('id', '>', $cursor)->whereIn('status', ['ready', 'failed'])
        ->where(fn ($query) => $query->whereNull('storage_disk')->orWhere('storage_disk', 'local'))
        ->orderBy('id')->limit(100)->get();
    $failures = 0;
    if ($this->option('apply')) {
        foreach ($documents as $document) {
            try {
                $copied = Cache::lock('document-edit:'.$document->id, 90)->get(function () use ($document, $storage) {
                    $storage->copy($document, 's3');

                    return Document::whereKey($document->id)->where('path', $document->path)
                        ->where('index_generation', $document->index_generation)->whereIn('status', ['ready', 'failed'])
                        ->where(fn ($query) => $query->whereNull('storage_disk')->orWhere('storage_disk', 'local'))
                        ->update(['storage_disk' => 's3']) === 1;
                });
                if ($copied) {
                    continue;
                }
                $this->warn('Document ID '.$document->id.': changed or locked.');
            } catch (DocumentStorageException $error) {
                $this->warn('Document ID '.$document->id.': '.$error->reason.'.');
            }
            $failures++;
        }
    }
    $this->info($documents->count().' considered, '.$failures.' failed. Last ID: '.($documents->last()?->id ?? $cursor).'.');

    return $failures > 0 ? 1 : 0;
})->purpose('Copy a bounded batch of legacy private uploads without deleting originals');

Artisan::command('review-notifications:prune {--apply : Delete expired inbox entries}', function (): int {
    $cutoff = now()->subDays(ReviewActivity::NOTIFICATION_RETENTION_DAYS);
    $expired = DB::table('review_notifications')->where('created_at', '<', $cutoff);
    if (! $this->option('apply')) {
        $this->info($expired->count().' expired review notifications.');

        return 0;
    }
    $deleted = 0;
    $expired->select('id')->chunkById(250, function ($rows) use ($cutoff, &$deleted) {
        $deleted += DB::table('review_notifications')->whereIn('id', $rows->pluck('id'))
            ->where('created_at', '<', $cutoff)->delete();
    });
    $this->info($deleted.' expired review notifications deleted.');

    return 0;
})->purpose('Prune expired review inbox entries while retaining review activity');

Schedule::command('review-notifications:prune --apply')->daily()->withoutOverlapping();

Artisan::command('review-notifications:overdue', function (ReviewActivity $activity): int {
    $this->info($activity->recordOverdue().' overdue review events recorded.');

    return 0;
})->purpose('Record overdue review notifications for the current deadlines');

Schedule::command('review-notifications:overdue')->everyFiveMinutes()->withoutOverlapping(10);
