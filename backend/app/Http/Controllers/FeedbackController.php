<?php

namespace App\Http\Controllers;

use App\Services\Workspace;
use Illuminate\Database\Query\Builder;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;

class FeedbackController extends Controller
{
    public function save(Request $request, int $conversation, int $message): JsonResponse
    {
        $workspace = Workspace::from($request);
        $data = $request->validate([
            'rating' => ['required', 'in:helpful,unhelpful'],
            'category' => ['nullable', 'in:retrieval,generation,document_quality,citation,authorization,outdated'],
            'note' => ['nullable', 'string', 'max:2000'],
            'suggested_question' => ['nullable', 'required_with:expected_answer', 'string', 'max:1000'],
            'expected_answer' => ['nullable', 'required_with:suggested_question', 'string', 'max:2000'],
        ]);
        DB::transaction(function () use ($workspace, $conversation, $message, $data) {
            $workspace->authorize(lock: true);
            $thread = $workspace->conversations()->lockForUpdate()->findOrFail($conversation);
            $answer = $thread->messages()->where('role', 'assistant')->findOrFail($message);
            $now = now();
            DB::table('answer_feedback')->upsert([[
                'workspace_key' => $workspace->indexOwner(), 'message_id' => $answer->id,
                'rating' => $data['rating'], 'category' => $data['category'] ?? null,
                'note' => $data['note'] ?? null, 'status' => 'pending', 'reviewer_id' => null, 'reviewed_at' => null,
                'suggested_question' => $data['suggested_question'] ?? null,
                'expected_answer' => $data['expected_answer'] ?? null,
                'created_at' => $now, 'updated_at' => $now,
            ]], ['message_id'], [
                'rating', 'category', 'note', 'status', 'reviewer_id', 'reviewed_at', 'suggested_question', 'expected_answer', 'updated_at',
            ]);
        });

        return response()->json(['status' => 'pending']);
    }

    public function index(Request $request): JsonResponse
    {
        $workspace = Workspace::from($request);
        $data = $request->validate(['status' => ['sometimes', 'in:pending,accepted,dismissed']]);
        $rows = DB::transaction(function () use ($workspace, $data) {
            $workspace->authorize(write: true, lock: true);

            return $this->query($workspace)->where('status', $data['status'] ?? 'pending')
                ->latest('id')->paginate(20, ['id', 'rating', 'category', 'note', 'suggested_question', 'expected_answer', 'status', 'updated_at']);
        });

        return response()->json($rows)->header('Cache-Control', 'private, no-store');
    }

    public function review(Request $request, int $feedback): JsonResponse
    {
        $workspace = Workspace::from($request);
        $data = $request->validate(['status' => ['required', 'in:accepted,dismissed']]);
        DB::transaction(function () use ($workspace, $feedback, $data) {
            $workspace->authorize(write: true, lock: true);
            $item = $this->query($workspace)->where('id', $feedback)->lockForUpdate()->first();
            abort_unless($item, 404);
            abort_unless($item->status === 'pending', 409, 'Feedback was already reviewed.');
            $this->query($workspace)->where('id', $feedback)->update([
                'status' => $data['status'], 'reviewer_id' => $workspace->userId,
                'reviewed_at' => now(), 'updated_at' => now(),
            ]);
        });

        return response()->json(['status' => $data['status']]);
    }

    public function evaluationCandidates(Request $request): JsonResponse
    {
        $workspace = Workspace::from($request);
        $rows = DB::transaction(function () use ($workspace) {
            $workspace->authorize(write: true, lock: true);

            return $this->query($workspace)->where('status', 'accepted')->whereNotNull('suggested_question')
                ->whereNotNull('expected_answer')->orderBy('id')->paginate(100, [
                    'id', 'category', 'suggested_question', 'expected_answer', 'reviewed_at',
                ]);
        });

        return response()->json($rows)->header('Cache-Control', 'private, no-store');
    }

    private function query(Workspace $workspace): Builder
    {
        return DB::table('answer_feedback')->where('workspace_key', $workspace->indexOwner());
    }
}
