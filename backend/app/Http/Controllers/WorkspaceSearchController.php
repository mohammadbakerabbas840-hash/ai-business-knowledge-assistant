<?php

namespace App\Http\Controllers;

use App\Models\Document;
use App\Models\Organization;
use App\Services\AiService;
use App\Services\Workspace;
use Illuminate\Database\Eloquent\Builder;
use Illuminate\Http\Client\ConnectionException;
use Illuminate\Http\Client\RequestException;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;

class WorkspaceSearchController extends Controller
{
    public function __invoke(Request $request, AiService $ai): JsonResponse
    {
        $data = $request->validate([
            'query' => ['required', 'string', 'min:2', 'max:120'],
            'mode' => ['sometimes', 'in:keyword,vector,hybrid'],
            'file_type' => ['sometimes', 'in:pdf,docx,txt,csv,xlsx,pptx,md'],
            'knowledge_base_id' => ['sometimes', 'integer', 'min:1'],
            'from' => ['sometimes', 'date_format:Y-m-d'],
            'to' => ['sometimes', 'date_format:Y-m-d'],
            'page' => ['sometimes', 'integer', 'min:1', 'max:5'],
        ]);
        $workspace = Workspace::from($request);
        if (isset($data['knowledge_base_id'])) {
            $workspace->knowledgeBases()->findOrFail($data['knowledge_base_id']);
        }
        $documents = $this->filteredDocuments($workspace, $data);
        $content = ['has_more' => false, 'passages' => []];
        $indexed = [];
        if (isset($data['mode'])) {
            $indexed = (clone $documents)->retrievable()->orderBy('id')->limit(251)->pluck('index_generation', 'id')->all();
            abort_if(count($indexed) > 250, 422, __('Narrow the document filters before searching.'));
            if ($indexed) {
                try {
                    $content = $ai->searchPassages($workspace->indexOwner(), array_keys($indexed), [
                        'query' => $data['query'], 'mode' => $data['mode'], 'page' => $data['page'] ?? 1,
                    ]);
                } catch (RequestException $error) {
                    abort_if($error->response->status() === 429 && $error->response->header('X-Provider-Error') === 'provider_budget_exceeded',
                        429, __('The workspace reached its external AI budget.'));
                    abort_if($error->response->status() === 403, 403, __('This workspace has not enabled provider processing.'));
                    abort_if($error->response->status() === 422, 422, __('Narrow the search filters or check the current embedding mode.'));
                    abort(503);
                } catch (ConnectionException) {
                    abort(503);
                }
            }
        }
        $pattern = Workspace::literalSearch($data['query']);
        $results = DB::transaction(function () use ($workspace, $data, $pattern, $documents, $content, $indexed) {
            if ($workspace->organizationId !== null) {
                Organization::query()->lockForUpdate()->findOrFail($workspace->organizationId, ['id']);
            }
            $workspace->authorize(lock: true);
            $ids = array_values(array_unique(array_column($content['passages'], 'document_id')));
            if ($workspace->organizationId !== null && $ids) {
                Document::where('organization_id', $workspace->organizationId)->whereIn('id', $ids)
                    ->orderBy('id')->lockForUpdate()->pluck('id');
            }
            $current = (clone $documents)->retrievable()->whereIn('id', $ids)->orderBy('id')->lockForUpdate()
                ->get(['id', 'name', 'index_generation'])->keyBy('id');
            foreach ($ids as $id) {
                abort_unless(isset($current[$id]) && $current[$id]->index_generation === $indexed[$id], 409,
                    __('The search results changed. Run the search again.'));
            }

            return [
                'passages' => array_map(fn ($passage) => [
                    ...$passage, 'name' => $current[$passage['document_id']]->name,
                ], $content['passages']),
                'has_more' => $content['has_more'],
                'documents' => $documents->where(fn ($match) => $match
                    ->whereRaw("LOWER(name) LIKE ? ESCAPE '!'", [$pattern])
                    ->orWhereRaw("LOWER(folder) LIKE ? ESCAPE '!'", [$pattern])
                    ->orWhereRaw("LOWER(CAST(tags AS TEXT)) LIKE ? ESCAPE '!'", [$pattern]))
                    ->latest('id')->limit(10)->get(['id', 'name', 'folder', 'status', 'publication_state']),
                'knowledge_bases' => $workspace->knowledgeBases()->where(fn ($match) => $match
                    ->whereRaw("LOWER(name) LIKE ? ESCAPE '!'", [$pattern])
                    ->orWhereRaw("LOWER(department) LIKE ? ESCAPE '!'", [$pattern]))
                    ->orderBy('name')->orderBy('id')->limit(10)->get(['id', 'name', 'department']),
                'conversations' => $workspace->searchConversations($data['query'])
                    ->latest('updated_at')->latest('id')->limit(10)->get(['id', 'title']),
                'shared_conversations' => $workspace->organizationId === null ? [] :
                    $workspace->sharedConversations()->whereRaw("LOWER(conversation_shares.title) LIKE ? ESCAPE '!'", [$pattern])
                        ->latest('conversation_shares.created_at')->orderByDesc('conversations.id')->limit(10)
                        ->get(['conversations.id', 'conversations.user_id', 'conversation_shares.title', 'conversation_shares.through_message_id'])
                        ->filter(function ($thread) use ($workspace) {
                            $ids = $workspace->lockConversationSources($thread);

                            return $workspace->sharedConversations()->where('conversations.id', $thread->id)
                                ->where('conversation_shares.through_message_id', $thread->through_message_id)
                                ->where('conversation_shares.title', $thread->title)->exists()
                                && $workspace->hasTrackedEvidence($thread->messages()->where('id', '<=', $thread->through_message_id)
                                    ->select(['id', 'sources', 'context_document_ids'])->cursor(), $ids);
                        })->map(function ($thread) use ($workspace) {
                            return [
                                ...$thread->only(['id', 'title']),
                                'unresolved_discussions' => $workspace->canDiscussConversation($thread)
                                    ? DB::table('conversation_comments')->where('conversation_id', $thread->id)
                                        ->whereNull('parent_id')->whereNull('deleted_at')->whereNull('resolved_at')->count()
                                    : null,
                            ];
                        })->values(),
                'reports' => $workspace->reports()->whereRaw("LOWER(title) LIKE ? ESCAPE '!'", [$pattern])
                    ->latest('id')->limit(10)->get(['id', 'title']),
            ];
        }, attempts: 3);

        return response()->json($results)->header('Cache-Control', 'private, no-store');
    }

    private function filteredDocuments(Workspace $workspace, array $data): Builder
    {
        return $workspace->documents()->screened()
            ->when(isset($data['file_type']), fn ($query) => $query->whereRaw('LOWER(name) LIKE ?', ['%.'.$data['file_type']]))
            ->when(isset($data['knowledge_base_id']), fn ($query) => $query->where('knowledge_base_id', $data['knowledge_base_id']))
            ->when(isset($data['from']), fn ($query) => $query->whereDate('created_at', '>=', $data['from']))
            ->when(isset($data['to']), fn ($query) => $query->whereDate('created_at', '<=', $data['to']));
    }
}
