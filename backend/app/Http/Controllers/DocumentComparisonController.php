<?php

namespace App\Http\Controllers;

use App\Models\Document;
use App\Services\AiService;
use App\Services\Workspace;
use Illuminate\Http\Client\ConnectionException;
use Illuminate\Http\Client\RequestException;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;

class DocumentComparisonController extends Controller
{
    public function store(Request $request, AiService $ai): JsonResponse
    {
        $data = $request->validate([
            'document_ids' => ['required', 'array', 'list', 'min:2', 'max:5'],
            'document_ids.*' => ['required', 'integer', 'distinct', 'min:1'],
        ]);
        $workspace = Workspace::from($request);
        $ids = $data['document_ids'];
        $selected = $workspace->documents()->whereIn('id', $ids)->where('status', 'ready')->screened();
        abort_unless($selected->count() === count($ids), 422, 'Select indexed documents you can access in this workspace.');
        try {
            $report = $ai->compare($workspace->indexOwner(), $ids);
        } catch (RequestException $error) {
            abort_if($error->response->status() === 422, 422, 'Reindex the selected documents in the current retrieval mode.');
            abort(503);
        } catch (ConnectionException) {
            abort(503);
        }

        $names = DB::transaction(function () use ($workspace, $ids, $selected) {
            $workspace->authorize(lock: true);
            if ($workspace->organizationId !== null) {
                Document::where('organization_id', $workspace->organizationId)->whereIn('id', $ids)
                    ->orderBy('id')->lockForUpdate()->pluck('id');
            }
            $names = $selected->orderBy('id')->lockForUpdate()->get(['id', 'name', 'version_series', 'version_number'])->keyBy('id');
            abort_unless($names->count() === count($ids), 409, 'The selected documents changed. Try again.');

            return $names;
        });

        return response()->json([
            ...$report, 'documents' => array_map(fn ($id) => [
                'id' => (string) $id,
                'name' => $names[$id]->name,
                'version_number' => $names[$id]->version_series === null ? null : $names[$id]->version_number,
            ], $ids),
        ])->header('Cache-Control', 'private, no-store');
    }
}
