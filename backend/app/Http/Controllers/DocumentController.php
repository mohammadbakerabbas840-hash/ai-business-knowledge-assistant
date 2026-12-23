<?php

namespace App\Http\Controllers;

use App\Jobs\IndexDocument;
use App\Models\Document;
use App\Models\Organization;
use App\Services\AiService;
use App\Services\DocumentStorage;
use App\Services\DocumentStorageException;
use App\Services\ProviderQualification;
use App\Services\Workspace;
use App\Services\WorkspaceNotifications;
use Illuminate\Database\Eloquent\Collection;
use Illuminate\Http\Client\ConnectionException;
use Illuminate\Http\Client\RequestException;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Http\Response;
use Illuminate\Http\UploadedFile;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Log;
use Illuminate\Support\Str;
use Laravel\Sanctum\PersonalAccessToken;
use Symfony\Component\HttpFoundation\StreamedResponse;
use Throwable;

class DocumentController extends Controller
{
    public function __construct(private readonly WorkspaceNotifications $notifications, private readonly DocumentStorage $storage) {}

    public function index(Request $request)
    {
        $workspace = Workspace::from($request);
        $filters = $request->validate(['knowledge_base_id' => ['sometimes', 'integer', 'min:1']]);
        $documents = $workspace->documents();
        if (isset($filters['knowledge_base_id'])) {
            $base = $workspace->knowledgeBases()->findOrFail($filters['knowledge_base_id']);
            $documents->where('knowledge_base_id', $base->id);
        }

        $page = $documents->latest('id')->paginate(20);
        if ($request->boolean('verify_index')) {
            $this->verifyIndexes($workspace, $page->getCollection());
        }

        return $page;
    }

    public function store(Request $request): JsonResponse
    {
        $workspace = Workspace::from($request);
        $workspace->authorize(write: true);
        $metadata = $request->validate([
            'file' => ['required', 'file', 'max:10240', 'mimes:pdf,docx,csv,txt,xlsx,pptx,md,markdown', 'extensions:pdf,docx,csv,txt,xlsx,pptx,md,markdown'],
            'restricted' => ['sometimes', 'boolean'],
            'supersedes_id' => ['sometimes', 'required', 'integer', 'min:1'],
            'recover_id' => ['sometimes', 'required', 'integer', 'min:1', 'prohibits:supersedes_id,restricted,knowledge_base_id,folder,tags,expires_on'],
            'knowledge_base_id' => ['sometimes', 'required', 'integer', 'min:1'],
            ...$this->metadataRules(),
        ]);
        unset($metadata['file'], $metadata['restricted'], $metadata['supersedes_id'], $metadata['recover_id']);
        $recovery = $request->integer('recover_id') ?: null;
        $predecessor = $request->integer('supersedes_id') ?: null;
        if ($predecessor !== null) {
            abort_if($request->has('restricted'), 422, 'Revisions inherit the current version’s access policy.');
            $workspace->documents()->findOrFail($predecessor);
        }
        $restricted = $request->boolean('restricted');
        abort_if($restricted && $workspace->organizationId === null, 422, 'Personal uploads are already private.');
        $file = $request->file('file');
        $extension = '.'.$file->getClientOriginalExtension();
        $stem = pathinfo($file->getClientOriginalName(), PATHINFO_FILENAME);
        $name = mb_strcut($stem, 0, 255 - strlen($extension), 'UTF-8').$extension;
        $digest = hash_file('sha256', $file->getPathname());
        $owner = $workspace->indexOwner();
        abort_unless($digest, 503, 'The document could not be read.');

        return Cache::lock("knowledge-upload:$owner:$digest", 60)->get(function () use ($digest, $file, $name, $owner, $workspace, $restricted, $predecessor, $metadata, $recovery) {
            $workspace->authorize(write: true);
            if (isset($metadata['knowledge_base_id'])) {
                $workspace->knowledgeBases()->findOrFail($metadata['knowledge_base_id']);
            }
            $existing = $recovery !== null ? $workspace->documents()->findOrFail($recovery) : $workspace->documents()->where('sha256', $digest)->first();
            if ($existing) {
                abort_if($recovery !== null && $existing->sha256 !== $digest, 422, 'Choose an identical copy of the original document.');
                abort_if($predecessor !== null, 409, 'The same file already exists in this workspace.');
                abort_if(isset($metadata['knowledge_base_id']) && $existing->knowledge_base_id !== (int) $metadata['knowledge_base_id'],
                    409, 'The same file already exists in another knowledge base.');
                abort_if($existing->status === 'deleting', 409, 'Wait until the previous copy is deleted.');
                abort_if($restricted && ! $existing->restricted, 409, 'An identical document is already shared. Change its access in the library.');

                if ($this->storage->exists($existing)) {
                    return response()->json($existing);
                }

                return $this->recoverUpload($workspace, $existing, $file, $owner, $digest);
            }
            $disk = $this->storage->configuredDisk();
            $path = $this->storage->store($file, $owner, $disk);
            try {
                $document = DB::transaction(function () use ($name, $workspace, $path, $disk, $digest, $restricted, $predecessor, $metadata) {
                    $workspace->authorize(write: true, lock: true);
                    $previous = $predecessor === null ? null : $workspace->documents()->findOrFail($predecessor);
                    $series = null;
                    $version = 1;
                    if ($previous !== null) {
                        $family = $previous->lockFamily();
                        $previous = $family->find($predecessor);
                        abort_unless($previous, 404);
                        abort_unless($previous->status === 'ready' && $previous->superseded_at === null && $previous->publication_state === 'published',
                            409, 'Upload revisions from the current published version.');
                        abort_if($family->contains(fn (Document $item) => $item->id !== $previous->id && $item->superseded_at === null),
                            409, 'A revision is already pending. Retry or delete it before uploading another.');
                        if ($previous->sha256 === null) {
                            $originalDigest = $this->storage->digest($previous);
                            abort_if($originalDigest === $digest, 409, 'The revision matches the current file.');
                        }
                        $series = $previous->version_series ?? (string) Str::uuid();
                        if ($previous->version_series === null) {
                            $previous->update(['version_series' => $series]);
                        }
                        $version = $family->max('version_number') + 1;
                        $restricted = $previous->restricted;
                        abort_if(isset($metadata['knowledge_base_id']) && $previous->knowledge_base_id !== (int) $metadata['knowledge_base_id'],
                            422, 'A revision stays in the same knowledge base.');
                        $metadata += [
                            'knowledge_base_id' => $previous->knowledge_base_id, 'folder' => $previous->folder,
                            'tags' => $previous->tags, 'expires_on' => $previous->expires_on?->toDateString(),
                        ];
                    }
                    $base = isset($metadata['knowledge_base_id'])
                        ? $workspace->knowledgeBases()->lockForUpdate()->findOrFail($metadata['knowledge_base_id'])
                        : null;
                    $document = Document::create([
                        ...$metadata,
                        'user_id' => $workspace->userId,
                        'organization_id' => $workspace->organizationId,
                        'name' => $name,
                        'path' => $path,
                        'storage_disk' => $disk,
                        'sha256' => $digest,
                        'status' => 'pending',
                        'screening_state' => 'pending',
                        'restricted' => $restricted,
                        'version_series' => $series,
                        'version_number' => $version,
                        'supersedes_id' => $predecessor,
                        'publication_state' => $base?->requires_approval ? 'draft' : 'published',
                    ]);
                    if ($document->publication_state === 'draft') {
                        $this->recordPublicationEvent($document, $workspace->userId, 'draft_created');
                    }
                    if ($previous !== null && $restricted) {
                        $granted = DB::table('document_access_grants')->where('document_id', $previous->id)->pluck('user_id');
                        $members = DB::table('organization_members')->where('organization_id', $workspace->organizationId)
                            ->whereIn('user_id', $granted)->orderBy('user_id')->lockForUpdate()->pluck('user_id');
                        DB::table('document_access_grants')->insert($members->map(
                            fn ($user) => ['document_id' => $document->id, 'user_id' => $user],
                        )->all());
                    }
                    if ($restricted) {
                        DB::table('organizations')->where('id', $workspace->organizationId)->update(['restricted_history' => true]);
                    }
                    $this->notifications->document($document, 'document_uploaded');
                    IndexDocument::dispatch($document->id, 0, $workspace->userId)->afterCommit();

                    return $document;
                });
            } catch (Throwable $error) {
                $this->discardUnreferencedUpload($disk, $path);
                throw $error;
            }

            return response()->json($document, 202);
        }) ?: abort(409, 'An identical upload is being processed.');
    }

    private function recoverUpload(Workspace $workspace, Document $existing, UploadedFile $file, string $owner, string $digest): JsonResponse
    {
        return Cache::lock('document-edit:'.$existing->id, 60)->get(function () use ($workspace, $existing, $file, $owner, $digest) {
            $existing = $workspace->documents()->findOrFail($existing->id);
            if ($this->storage->exists($existing)) {
                return response()->json($existing);
            }
            abort_if($existing->screening_state === 'infected', 409, __('This document was rejected by malware screening.'));
            $disk = $this->storage->configuredDisk();
            $path = $this->storage->store($file, $owner, $disk);
            try {
                $document = DB::transaction(function () use ($workspace, $existing, $digest, $disk, $path) {
                    $workspace->authorize(write: true, lock: true);
                    $document = $workspace->documents()->lockForUpdate()->findOrFail($existing->id);
                    abort_unless($document->sha256 === $digest && $document->path === $existing->path
                        && $document->storage_disk === $existing->storage_disk && in_array($document->status, ['failed', 'ready'], true), 409,
                        'The document changed. Refresh and try again.');
                    abort_if($document->screening_state === 'infected', 409, __('This document was rejected by malware screening.'));
                    if ($document->status === 'ready' && $document->superseded_at === null) {
                        $this->ensureNoOpenRevision($document, $document->lockFamily());
                    }
                    $document->update([...Document::resetScreening(), 'path' => $path, 'storage_disk' => $disk, 'status' => 'pending', 'error' => null,
                        'index_started_at' => null, 'index_generation' => $document->index_generation + 1]);
                    IndexDocument::dispatch($document->id, $document->index_generation, $workspace->userId)->afterCommit();

                    return $document;
                });
            } catch (Throwable $error) {
                $this->discardUnreferencedUpload($disk, $path);
                throw $error;
            }

            return response()->json($document, 202);
        }) ?: abort(409, 'This document is being updated.');
    }

    private function discardUnreferencedUpload(string $disk, string $path): void
    {
        try {
            if (! Document::where('path', $path)->exists()) {
                $this->storage->delete($disk, $path);
            }
        } catch (Throwable) {
            Log::warning('knowledge.unreferenced_upload_cleanup_failed', ['disk' => $disk]);
        }
    }

    public function show(Request $request, int $document): Document
    {
        $workspace = Workspace::from($request);
        $record = $workspace->documents()->findOrFail($document);
        if ($request->boolean('verify_index')) {
            $this->verifyIndexes($workspace, new Collection([$record]));
        }

        return $record;
    }

    private function verifyIndexes(Workspace $workspace, Collection $documents): void
    {
        $ready = $documents->where('status', 'ready');
        if (Document::requiresScreening() && $ready->isNotEmpty()) {
            $eligible = $workspace->documents()->whereKey($ready->modelKeys())->screened()->pluck('id')->flip();
            foreach ($ready as $document) {
                if (! $eligible->has($document->id)) {
                    $document->setAttribute('index_compatibility', 'reindex_required');
                }
            }
            $ready = $ready->filter(fn (Document $document): bool => $eligible->has($document->id));
        }
        if ($ready->isEmpty()) {
            return;
        }

        try {
            $indexes = app(AiService::class)->indexStatus($workspace->indexOwner(), array_map('strval', $ready->modelKeys()));
        } catch (ConnectionException|RequestException|\RuntimeException) {
            $indexes = null;
        }

        $workspace->authorize();
        abort_unless($workspace->documents()->whereKey($ready->modelKeys())->count() === $ready->count(), 404);
        foreach ($ready as $document) {
            $index = $indexes[$document->id] ?? null;
            $document->setAttribute('index_compatibility', $indexes === null ? 'unknown'
                : (($index['generation'] ?? null) === (int) $document->index_generation && ($index['chunks'] ?? 0) > 0
                    ? 'compatible' : 'reindex_required'));
        }
    }

    public function download(Request $request, int $document, AiService $ai): StreamedResponse
    {
        $workspace = Workspace::from($request);
        $selected = $workspace->documents()->whereKey($document)->where('status', '!=', 'deleting');
        $record = (clone $selected)->firstOrFail();
        abort_unless((clone $selected)->screened()->exists(), 409, __('This original is quarantined pending malware screening.'));
        $credential = $request->bearerToken() === null ? null : $request->user()->currentAccessToken();
        $authorizeDownload = static function () use ($credential): void {
            if ($credential instanceof PersonalAccessToken) {
                $active = $credential->fresh();
                abort_if($active === null || $active->expires_at?->isPast(), 401);
            }
        };
        $file = $this->storage->verifiedRead($record);
        try {
            $authorizeDownload();
            $current = $selected->screened()->firstOrFail();
            abort_unless($current->index_generation === $record->index_generation && $current->path === $record->path && $current->storage_disk === $record->storage_disk
                && $current->sha256 === $record->sha256, 409);

            if (Document::requiresScreening()) {
                try {
                    $index = $ai->indexStatus($workspace->indexOwner(), [(string) $document]);
                } catch (ConnectionException|RequestException|\RuntimeException) {
                    abort(503);
                }
                abort_unless(($index[$document]['generation'] ?? null) === $current->index_generation, 409,
                    __('This original is quarantined pending malware screening.'));
                abort_unless((clone $selected)->where('index_generation', $current->index_generation)
                    ->where('sha256', $current->sha256)->exists(), 409);
            }

            $authorizeDownload();
            $workspace->authorize();

            return response()->streamDownload(function () use ($file): void {
                try {
                    fpassthru($file);
                } finally {
                    fclose($file);
                }
            }, $record->name, ['Content-Type' => 'application/octet-stream', 'Cache-Control' => 'private, no-store',
                'X-Content-Type-Options' => 'nosniff']);
        } catch (Throwable $error) {
            fclose($file);
            throw $error;
        }
    }

    public function preview(Request $request, int $document, AiService $ai): JsonResponse
    {
        $workspace = Workspace::from($request);
        $options = array_filter($request->validate([
            'offset' => ['sometimes', 'integer', 'min:0', 'max:10000'],
            'location' => ['sometimes', 'string', 'max:255'],
            'excerpt' => ['sometimes', 'string', 'max:4096'],
        ]), fn ($value) => $value !== null);
        $selected = $workspace->documents()->whereKey($document)->where('status', 'ready')->screened();
        $before = (clone $selected)->firstOrFail(['id', 'index_generation']);
        try {
            $preview = $ai->preview($workspace->indexOwner(), $document, $options);
        } catch (RequestException $error) {
            abort_if($error->response->status() === 404, 409, 'The indexed preview is unavailable in the current mode.');
            abort(503);
        } catch (ConnectionException) {
            abort(503);
        }

        $metadata = DB::transaction(function () use ($workspace, $selected, $before, $document) {
            $workspace->authorize(lock: true);
            if ($workspace->organizationId !== null) {
                Document::where('organization_id', $workspace->organizationId)->whereKey($document)
                    ->lockForUpdate()->first(['id']);
            }
            $current = $selected->lockForUpdate()->firstOrFail([
                'id', 'name', 'version_series', 'version_number', 'superseded_at', 'index_generation',
            ]);
            abort_unless($current->index_generation === $before->index_generation, 409, 'The document changed. Open it again.');

            return $current->only(['id', 'name', 'version_number', 'superseded_at']);
        });

        return response()->json(['document' => $metadata, ...$preview])->header('Cache-Control', 'private, no-store');
    }

    public function spreadsheetAnalysis(Request $request, int $document, AiService $ai): JsonResponse|Response
    {
        $workspace = Workspace::from($request);
        $options = $request->validate(['sheet' => ['nullable', 'string', 'max:100'],
            'question' => ['required_with:export', 'nullable', 'string', 'max:160'],
            'export' => ['sometimes', 'in:xlsx,pdf']]);
        $selected = $workspace->documents()->whereKey($document)->retrievable();
        $source = (clone $selected)->firstOrFail();
        abort_unless(in_array(strtolower(pathinfo($source->name, PATHINFO_EXTENSION)), ['csv', 'xlsx'], true), 422, __('Choose a CSV or XLSX document.'));
        $pdf = ($options['export'] ?? null) === 'pdf';
        if ($pdf) {
            $options['locale'] = app()->getLocale() === 'ar' ? 'ar' : 'en';
            $options['workspace'] = $workspace->organizationId === null ? 'Personal workspace'
                : Organization::whereKey($workspace->organizationId)->value('name');
        }
        try {
            $analysis = $ai->analyzeSpreadsheet($source, $options);
        } catch (RequestException $error) {
            if ($error->response->status() === 422 && $error->response->header('X-Index-Error') === 'malware_detected') {
                abort(422, __('This document was rejected by malware screening.'));
            }
            $detail = $error->response->json('detail');
            abort_if($error->response->status() === 422, 422,
                is_string($detail) && mb_strlen($detail) <= 250 ? __($detail) : __('The spreadsheet could not be analyzed.'));
            abort(503);
        } catch (ConnectionException) {
            abort(503);
        }
        DB::transaction(function () use ($workspace, $selected, $source, $ai) {
            if ($workspace->organizationId !== null) {
                Organization::whereKey($workspace->organizationId)->lockForUpdate()->firstOrFail(['id']);
            }
            $workspace->authorize(lock: true);
            if ($workspace->organizationId !== null) {
                Document::where('organization_id', $workspace->organizationId)->whereKey($source->id)->lockForUpdate()->first(['id']);
            }
            $current = $selected->lockForUpdate()->firstOrFail(['id', 'index_generation']);
            abort_unless($current->index_generation === $source->index_generation, 409, __('The spreadsheet changed. Open it again.'));
            $ai->verifyScreenedIndex($workspace, [$source->id]);
        }, attempts: 3);
        if ($pdf) {
            $encoded = $analysis['pdf_base64'] ?? null;
            abort_unless(is_string($encoded) && strlen($encoded) <= 2_000_000, 502);
            $bytes = base64_decode($encoded, true);
            abort_unless(is_string($bytes) && str_starts_with($bytes, '%PDF-'), 502);

            return response($bytes)->withHeaders([
                'Content-Type' => 'application/pdf',
                'Content-Disposition' => 'attachment; filename="spreadsheet-analysis.pdf"',
                'Cache-Control' => 'private, no-store',
                'X-Content-Type-Options' => 'nosniff',
            ]);
        }

        return response()->json($analysis)->header('Cache-Control', 'private, no-store');
    }

    public function versions(Request $request, int $document): JsonResponse
    {
        $workspace = Workspace::from($request);
        $record = $workspace->documents()->findOrFail($document);
        $family = $workspace->documents();
        if ($record->version_series !== null) {
            $family->where('version_series', $record->version_series);
        } else {
            $family->whereKey($record->id);
        }

        return response()->json($family->orderByDesc('version_number')->paginate(20));
    }

    public function metadata(Request $request, int $document): JsonResponse
    {
        $workspace = Workspace::from($request);
        $data = $request->validate($this->metadataRules());
        $updated = DB::transaction(function () use ($workspace, $data, $document) {
            $workspace->authorize(write: true, lock: true);
            $record = $workspace->documents()->lockForUpdate()->findOrFail($document);
            abort_if($record->status === 'deleting', 409, 'This document is being deleted.');
            $record->update($data);
            if ($record->wasChanged()) {
                $this->recordPublicationEvent($record, $workspace->userId, 'metadata_updated');
            }

            return $record;
        });

        return response()->json($updated);
    }

    public function publish(Request $request, int $document, AiService $ai): JsonResponse
    {
        $workspace = Workspace::from($request);
        $published = DB::transaction(function () use ($workspace, $document, $ai) {
            $workspace->authorize(write: true, lock: true);
            $family = $workspace->documents()->findOrFail($document)->lockFamily();
            $record = $family->find($document);
            abort_unless($record, 404);
            abort_unless($workspace->documents()->whereKey($record->id)->screened()->exists(), 409, __('This original is quarantined pending malware screening.'));
            abort_unless($record->status === 'ready' && $record->publication_state === 'draft' && $record->superseded_at === null,
                409, 'Only a ready draft can be published.');
            abort_if($record->expires_on !== null && $record->expires_on->toDateString() < now()->toDateString(),
                409, 'Set a current expiration date before publishing.');
            $ai->verifyScreenedIndex($workspace, [$record->id]);
            try {
                $record->archivePredecessor($family);
            } catch (\RuntimeException) {
                abort(409, 'The previous version is no longer available.');
            }
            $record->update(['publication_state' => 'published']);
            $this->recordPublicationEvent($record, $workspace->userId, 'published');
            if ($record->supersedes_id !== null) {
                $this->notifications->document($record, 'document_version_published');
            }

            return $record;
        }, attempts: 3);

        return response()->json($published);
    }

    public function publicationHistory(Request $request, int $document): JsonResponse
    {
        $workspace = Workspace::from($request);
        $workspace->authorize(write: true);
        $record = $workspace->documents()->findOrFail($document);

        return response()->json(DB::table('document_publication_events')->where('document_id', $record->id)
            ->orderByDesc('id')->paginate(20, ['event', 'user_id', 'created_at']));
    }

    private function recordPublicationEvent(Document $document, int $user, string $event): void
    {
        DB::table('document_publication_events')->insert([
            'document_id' => $document->id, 'user_id' => $user, 'event' => $event, 'created_at' => now(),
        ]);
    }

    private function metadataRules(): array
    {
        return [
            'folder' => ['sometimes', 'nullable', 'string', 'max:100'],
            'expires_on' => ['sometimes', 'nullable', 'date_format:Y-m-d'],
            'tags' => ['sometimes', 'nullable', 'array', 'list', 'max:10'],
            'tags.*' => ['required', 'string', 'distinct', 'max:40'],
        ];
    }

    public function access(Request $request, int $document): array
    {
        $workspace = Workspace::from($request);
        abort_if($workspace->organizationId === null, 404);
        $workspace->authorize(write: true);
        $record = $workspace->documents()->findOrFail($document);

        return [
            'restricted' => $record->restricted,
            'user_ids' => DB::table('document_access_grants')->where('document_id', $record->id)
                ->orderBy('user_id')->pluck('user_id'),
        ];
    }

    public function updateAccess(Request $request, int $document): Response
    {
        $workspace = Workspace::from($request);
        abort_if($workspace->organizationId === null, 404);
        $workspace->authorize(write: true);
        $data = $request->validate([
            'restricted' => ['required', 'boolean'],
            'user_ids' => ['present', 'array', 'list', 'max:100'],
            'user_ids.*' => ['required', 'integer', 'min:1', 'distinct'],
        ]);
        $restricted = $request->boolean('restricted');
        $ids = $restricted ? $data['user_ids'] : [];
        DB::transaction(function () use ($workspace, $document, $restricted, $ids) {
            Organization::whereKey($workspace->organizationId)->lockForUpdate()->firstOrFail(['id']);
            $workspace->authorize(write: true, lock: true);
            $family = $workspace->documents()->findOrFail($document)->lockFamily();
            $record = $family->find($document);
            abort_unless($record, 404);
            abort_if($family->contains('status', 'deleting'), 409, 'A version of this document is being deleted.');
            $members = DB::table('organization_members')->where('organization_id', $workspace->organizationId)
                ->whereIn('user_id', $ids)->orderBy('user_id')->lockForUpdate()->pluck('user_id');
            abort_unless($members->count() === count($ids), 422, 'All grants must refer to members of this organization.');
            $previous = DB::table('document_access_grants')->where('document_id', $document)->pluck('user_id');
            DB::table('document_access_grants')->whereIn('document_id', $family->modelKeys())->delete();
            if ($restricted) {
                DB::table('organizations')->where('id', $workspace->organizationId)->update(['restricted_history' => true]);
                if ($ids) {
                    foreach ($family as $version) {
                        DB::table('document_access_grants')->insert(array_map(
                            fn ($user) => ['document_id' => $version->id, 'user_id' => $user], $ids,
                        ));
                    }
                }
            }
            $record->family()->update(['restricted' => $restricted]);
            if ($restricted) {
                $change = (string) Str::uuid();
                foreach ($members->diff($previous) as $user) {
                    if ((int) $user !== $workspace->userId) {
                        $this->notifications->record($workspace->organizationId, (int) $user, 'document_access_granted',
                            'grant:'.$change, document: $document);
                    }
                }
                foreach ($previous->diff($members) as $user) {
                    if ((int) $user !== $workspace->userId && ! (new Workspace((int) $user, $workspace->organizationId))
                        ->documents()->whereKey($document)->exists()) {
                        $this->notifications->record($workspace->organizationId, (int) $user, 'document_access_revoked',
                            'revoke:'.$change, document: $document);
                    }
                }
            }
        }, attempts: 3);

        return response()->noContent();
    }

    public function retry(Request $request, int $document, ProviderQualification $qualification, AiService $ai)
    {
        $workspace = Workspace::from($request);
        $workspace->documents()->findOrFail($document);
        $workspace->authorize(write: true);
        $qualification->authorizeReindex($workspace, $document);

        return Cache::lock('document-edit:'.$document, 60)->get(function () use ($workspace, $document, $qualification, $ai) {
            if ($qualification->enabled()) {
                $policy = $ai->providerPolicy($workspace->indexOwner(), $workspace->userId, [$document]);
                abort_unless(isset($policy['X-Qualification-Scope']), 403);
                $status = $ai->qualificationStatus();
                abort_unless(($status['mode'] ?? null) === 'provider' && ($status['reindex_used'] ?? null) === false, 409);
            }

            return DB::transaction(function () use ($workspace, $document, $qualification) {
                $workspace->authorize(write: true, lock: true);
                $family = $workspace->documents()->findOrFail($document)->lockFamily();
                $owned = $family->find($document);
                abort_unless($owned, 404);
                $qualification->authorizeReindex($workspace, $document);
                abort_if($owned->screening_state === 'infected', 409, __('This document was rejected by malware screening.'));
                abort_unless(in_array($owned->status, ['ready', 'failed'], true), 409, 'Wait for indexing to finish.');
                if (! $this->storage->exists($owned)) {
                    $error = new DocumentStorageException('original_missing');
                    $owned->update(['status' => 'failed', 'error' => $error->getMessage(), 'index_started_at' => null]);

                    return response()->json(['message' => $error->getMessage()], 409);
                }
                if ($owned->status === 'ready' && $owned->superseded_at === null) {
                    $this->ensureNoOpenRevision($owned, $family);
                }
                $owned->update([...Document::resetScreening(), 'status' => 'pending', 'error' => null, 'index_started_at' => null,
                    'index_generation' => $owned->index_generation + 1]);
                IndexDocument::dispatch($owned->id, $owned->index_generation, $workspace->userId, $qualification->enabled())->afterCommit();

                return response()->json($owned->fresh(), 202);
            });
        }) ?: abort(409, 'This document is being updated.');
    }

    public function destroy(Request $request, int $document, AiService $ai): Response|JsonResponse
    {
        $workspace = Workspace::from($request);
        $workspace->documents()->findOrFail($document);
        $workspace->authorize(write: true);

        return Cache::lock('document-edit:'.$document, 60)->get(function () use ($workspace, $document, $ai) {
            $owned = DB::transaction(function () use ($workspace, $document) {
                $workspace->authorize(write: true, lock: true);
                $family = $workspace->documents()->findOrFail($document)->lockFamily();
                $owned = $family->find($document);
                abort_unless($owned, 404);
                abort_unless(in_array($owned->status, ['pending', 'processing', 'ready', 'failed', 'deleting'], true), 409);
                if ($owned->status === 'ready' && $owned->superseded_at === null) {
                    $this->ensureNoOpenRevision($owned, $family);
                }
                $owned->update(['status' => 'deleting']);

                return $owned;
            });

            try {
                $ai->remove($owned);
            } catch (ConnectionException|RequestException) {
                return response()->json(['message' => 'Could not remove the index. Try deleting the document again.'], 503);
            }

            $this->storage->delete($this->storage->diskFor($owned), $owned->path);
            $owned->delete();

            return response()->noContent();
        }) ?: abort(409, 'This document is being updated.');
    }

    private function ensureNoOpenRevision(Document $document, Collection $family): void
    {
        abort_if($family->contains(fn (Document $item) => $item->id !== $document->id && $item->superseded_at === null),
            409, 'Resolve the pending revision before changing the current version.');
    }
}
