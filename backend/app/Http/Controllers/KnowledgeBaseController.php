<?php

namespace App\Http\Controllers;

use App\Services\Workspace;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;

class KnowledgeBaseController extends Controller
{
    public function index(Request $request): JsonResponse
    {
        return response()->json(Workspace::from($request)->knowledgeBases()->orderBy('name')->orderBy('id')->paginate(20));
    }

    public function store(Request $request): JsonResponse
    {
        $workspace = Workspace::from($request);
        $data = $this->validateSettings($request);
        $base = DB::transaction(function () use ($workspace, $data) {
            $workspace->authorize(write: true, lock: true);

            return $workspace->knowledgeBases()->create([
                ...$data, 'user_id' => $workspace->userId, 'organization_id' => $workspace->organizationId,
            ]);
        });

        return response()->json($base, 201);
    }

    public function update(Request $request, int $knowledgeBase): JsonResponse
    {
        $workspace = Workspace::from($request);
        $data = $this->validateSettings($request);
        $base = DB::transaction(function () use ($workspace, $data, $knowledgeBase) {
            $workspace->authorize(write: true, lock: true);
            $base = $workspace->knowledgeBases()->lockForUpdate()->findOrFail($knowledgeBase);
            $base->update($data);

            return $base;
        });

        return response()->json($base);
    }

    private function validateSettings(Request $request): array
    {
        return $request->validate([
            'name' => ['required', 'string', 'max:100'],
            'department' => ['nullable', 'string', 'max:100'],
            'requires_approval' => ['required', 'boolean'],
        ]);
    }
}
