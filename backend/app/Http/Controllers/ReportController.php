<?php

namespace App\Http\Controllers;

use App\Models\BusinessReport;
use App\Models\Document;
use App\Services\AiService;
use App\Services\Workspace;
use App\Services\WorkspaceUsage;
use Illuminate\Http\Client\ConnectionException;
use Illuminate\Http\Client\RequestException;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Http\Response;
use Illuminate\Support\Facades\DB;
use Illuminate\Validation\Rule;

class ReportController extends Controller
{
    private const TEMPLATES = [
        'executive' => 'Executive summary',
        'performance' => 'Performance report',
        'policy' => 'Policy summary',
        'research' => 'Research report',
        'department' => 'Department report',
        'comparison' => 'Document comparison',
    ];

    public function index(Request $request): JsonResponse
    {
        return response()->json(Workspace::from($request)->reports()->latest('id')
            ->paginate(20, ['id', 'title', 'template', 'updated_at']))
            ->header('Cache-Control', 'private, no-store');
    }

    public function show(Request $request, int $report): JsonResponse
    {
        return response()->json(Workspace::from($request)->reports()->findOrFail($report))->header('Cache-Control', 'private, no-store');
    }

    public function store(Request $request, AiService $ai, WorkspaceUsage $usage): JsonResponse
    {
        $data = $request->validate([
            'template' => ['required', Rule::in(array_keys(self::TEMPLATES))],
            'document_ids' => ['required', 'array', 'list', 'min:1', 'max:10'],
            'document_ids.*' => ['required', 'integer', 'min:1', 'distinct'],
        ]);
        $workspace = Workspace::from($request);
        $ids = $data['document_ids'];
        $title = self::TEMPLATES[$data['template']];
        abort_if($data['template'] === 'comparison' && count($ids) < 2, 422, 'Select at least two documents for a comparison report.');
        abort_unless($workspace->documents()->whereIn('id', $ids)->retrievable()->count() === count($ids), 422,
            'Select current published documents you can access.');
        $usage->reserve($workspace);
        $start = hrtime(true);
        $instruction = $data['template'] === 'comparison'
            ? 'Compare the selected documents. Cite the similarities, differences and relevant limitations.'
            : "Summarize the selected documents in English as a $title. Include important evidence and limitations. Cite only supported statements.";
        try {
            $answer = $ai->chat($workspace->indexOwner(), $ids, $instruction);
        } catch (ConnectionException|RequestException $error) {
            $usage->record($workspace, (int) ((hrtime(true) - $start) / 1_000_000), null);
            abort_if($error instanceof RequestException && $error->response->status() === 403, 403, __('This workspace has not enabled provider processing.'));
            abort_if($error instanceof RequestException && $error->response->status() === 422, 422,
                'Check the workspace model and reindex the selected documents if retrieval mode changed.');
            abort(503);
        }
        $usage->record($workspace, (int) ((hrtime(true) - $start) / 1_000_000), $answer);
        abort_if(empty($answer['sources']), 422, 'There is insufficient evidence to create the report.');
        $draft = DB::transaction(function () use ($workspace, $ids, $title, $data, $answer) {
            $workspace->authorize(lock: true);
            $this->lockDocuments($workspace, $ids);
            $names = $workspace->documents()->whereIn('id', $ids)->retrievable()->pluck('name', 'id');
            abort_unless($names->count() === count($ids), 409, 'Document access changed. Generate the report again.');
            $draft = BusinessReport::create([
                'user_id' => $workspace->userId, 'organization_id' => $workspace->organizationId,
                'title' => $title, 'template' => $data['template'], 'model' => $answer['model'],
                'body' => $answer['answer'], 'sources' => array_map(
                    fn (array $source) => [...$source, 'name' => $names->get((int) $source['document_id'])], $answer['sources'],
                ),
            ]);
            DB::table('business_report_documents')->insert(array_map(
                fn ($id) => ['business_report_id' => $draft->id, 'document_id' => $id], $ids,
            ));

            return $draft;
        });

        return response()->json($draft, 201)->header('Cache-Control', 'private, no-store');
    }

    public function update(Request $request, int $report): JsonResponse
    {
        $workspace = Workspace::from($request);
        $data = $request->validate(['title' => ['required', 'string', 'max:120'], 'body' => ['required', 'string', 'max:16000']]);
        $draft = DB::transaction(function () use ($workspace, $report, $data) {
            $workspace->authorize(lock: true);
            $draft = $this->authorizedForWrite($workspace, $report);
            $draft->update([...$data, 'edited_at' => now()]);

            return $draft;
        });

        return response()->json($draft)->header('Cache-Control', 'private, no-store');
    }

    public function export(Request $request, int $report, AiService $ai): Response
    {
        $workspace = Workspace::from($request);
        $draft = $workspace->reports()->findOrFail($report);
        try {
            $file = $ai->renderReport($draft);
        } catch (ConnectionException|RequestException) {
            abort(503);
        }
        DB::transaction(function () use ($workspace, $report, $draft) {
            $workspace->authorize(lock: true);
            $latest = $this->authorizedForWrite($workspace, $report);
            abort_if($latest->title !== $draft->title || $latest->body !== $draft->body || $latest->edited_at != $draft->edited_at,
                409, 'The draft changed. Export it again.');
        });

        return response($file)
            ->header('Content-Type', AiService::DOCX)
            ->header('Content-Disposition', 'attachment; filename="business-report.docx"')
            ->header('Cache-Control', 'private, no-store');
    }

    public function destroy(Request $request, int $report): Response
    {
        $workspace = Workspace::from($request);
        DB::transaction(function () use ($workspace, $report) {
            $workspace->authorize(lock: true);
            $this->authorizedForWrite($workspace, $report)->delete();
        });

        return response()->noContent();
    }

    private function authorizedForWrite(Workspace $workspace, int $report): BusinessReport
    {
        $draft = $workspace->reports()->lockForUpdate()->findOrFail($report);
        $ids = DB::table('business_report_documents')->where('business_report_id', $report)->pluck('document_id')->all();
        $this->lockDocuments($workspace, $ids);

        return $workspace->reports()->findOrFail($draft->id);
    }

    private function lockDocuments(Workspace $workspace, array $ids): void
    {
        // The subsequent scoped query checks grants after waiting for document updates.
        Document::where('organization_id', $workspace->organizationId)->whereIn('id', $ids)->orderBy('id')->lockForUpdate()->pluck('id');
    }
}
