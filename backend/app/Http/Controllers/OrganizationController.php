<?php

namespace App\Http\Controllers;

use App\Models\Conversation;
use App\Models\Organization;
use App\Models\User;
use App\Services\AiService;
use App\Services\ProviderQualification;
use App\Services\WorkspaceNotifications;
use Illuminate\Http\Client\ConnectionException;
use Illuminate\Http\Client\RequestException;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Http\Response;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Str;

class OrganizationController extends Controller
{
    public function __construct(private readonly WorkspaceNotifications $notifications) {}

    public function index(Request $request): JsonResponse
    {
        return response()->json(Organization::query()
            ->join('organization_members', 'organizations.id', '=', 'organization_members.organization_id')
            ->where('organization_members.user_id', $request->user()->id)
            ->orderBy('organizations.name')->orderBy('organizations.id')
            ->get(['organizations.id', 'organizations.name', 'organizations.daily_chat_limit',
                'organizations.allows_provider_processing', 'organizations.provider_model',
                'organizations.provider_daily_budget_microusd', 'organizations.provider_allowed_models', 'organization_members.role']));
    }

    public function store(Request $request): JsonResponse
    {
        $data = $request->validate(['name' => ['required', 'string', 'max:100']]);
        $organization = DB::transaction(function () use ($data, $request) {
            $organization = Organization::create($data);
            $organization->members()->attach($request->user()->id, ['role' => 'owner']);

            return $organization;
        });

        return response()->json(['id' => $organization->id, 'name' => $organization->name, 'role' => 'owner'], 201);
    }

    public function members(Request $request, string $organization): JsonResponse
    {
        $workspace = $this->owned($request, $organization);
        $members = $workspace->members()->orderBy('users.name')
            ->get(['users.id', 'users.name'])
            ->map(fn (User $user) => ['id' => $user->id, 'name' => $user->name, 'role' => $user->pivot->role]);

        return response()->json($members);
    }

    public function updateLimits(Request $request, string $organization): JsonResponse
    {
        $workspace = $this->owned($request, $organization);
        $data = $request->validate(['daily_chat_limit' => ['present', 'nullable', 'integer', 'min:0', 'max:100000']]);
        $workspace->update(['daily_chat_limit' => $data['daily_chat_limit']]);

        return response()->json(['daily_chat_limit' => $workspace->daily_chat_limit]);
    }

    public function updateProviderPolicy(Request $request, string $organization, AiService $ai, ProviderQualification $qualification): JsonResponse
    {
        $workspace = $this->owned($request, $organization);
        $data = $request->validate([
            'allows_provider_processing' => ['required', 'boolean'],
            'provider_model' => ['sometimes', 'nullable', 'string', 'max:100', 'regex:/^[A-Za-z0-9][A-Za-z0-9_.:+\/-]*$/D'],
            'provider_daily_budget_microusd' => ['sometimes', 'nullable', 'integer', 'min:0', 'max:1000000000'],
            'provider_allowed_models' => ['sometimes', 'nullable', 'array', 'list', 'max:16'],
            'provider_allowed_models.*' => ['required', 'distinct', 'string', 'max:100', 'regex:/^[A-Za-z0-9][A-Za-z0-9_.:+\/-]*$/D'],
        ]);
        $model = array_key_exists('provider_model', $data) ? $data['provider_model'] : $workspace->provider_model;
        $allowed = array_key_exists('provider_allowed_models', $data) ? ($data['provider_allowed_models'] ?: null) : $workspace->provider_allowed_models;
        if (array_key_exists('provider_allowed_models', $data)) {
            $data['provider_allowed_models'] = $allowed;
        }
        abort_if($model !== null && $allowed !== null && ! in_array($model, $allowed, true), 422, 'Choose a configured provider model.');
        $added = array_diff(array_filter([$model, ...($allowed ?? [])]), array_filter([$workspace->provider_model, ...($workspace->provider_allowed_models ?? [])]));
        if ($qualification->enabled()) {
            $scope = $qualification->scope();
            abort_unless($organization === $scope['organization'] && (string) $request->user()->id === $scope['operator'], 403);
            $models = $allowed ?? [];
            sort($models, SORT_STRING);
            $disableOnly = $data === ['allows_provider_processing' => false];
            $budget = array_key_exists('provider_daily_budget_microusd', $data)
                ? $data['provider_daily_budget_microusd'] : $workspace->provider_daily_budget_microusd;
            abort_unless($disableOnly || ($model === null && $models === $scope['models']
                && (int) $budget === 30000
                && (int) $workspace->daily_chat_limit === 4), 403, 'Provider qualification settings are locked.');
        } elseif ($added !== []) {
            try {
                $models = array_column($ai->models(), 'id');
            } catch (ConnectionException|RequestException) {
                abort(503);
            }
            abort_if(in_array(AiService::LOCAL_MODEL, $added, true) || array_diff($added, $models) !== [], 422, 'Choose a configured provider model.');
        }
        $workspace->update($data);

        return response()->json($workspace->only(['allows_provider_processing', 'provider_model', 'provider_daily_budget_microusd', 'provider_allowed_models']));
    }

    public function saveMember(Request $request, string $organization): Response
    {
        $workspace = $this->owned($request, $organization);
        $data = $request->validate(['user_id' => ['required', 'integer', 'min:1'], 'role' => ['required', 'in:member,manager']]);
        $member = User::find($data['user_id']);
        abort_unless($member, 422, __('Use an existing account ID.'));
        abort_if($member->id === $request->user()->id, 422, 'The owner role cannot be changed.');
        DB::transaction(function () use ($workspace, $member, $data) {
            Organization::whereKey($workspace->id)->lockForUpdate()->firstOrFail();
            $workspace->revokeInvitations($member->id);
            $role = $workspace->members()->where('users.id', $member->id)->first()?->pivot->role;
            if ($role === $data['role']) {
                return;
            }
            DB::table('organization_members')->upsert([
                'organization_id' => $workspace->id, 'user_id' => $member->id, 'role' => $data['role'],
            ], ['organization_id', 'user_id'], ['role']);
            $this->notifications->record($workspace->id, $member->id, $role === null ? 'member_added' : 'member_role_changed',
                'membership:'.Str::uuid());
        }, attempts: 3);

        return response()->noContent();
    }

    public function removeMember(Request $request, string $organization, int $member): Response
    {
        $workspace = $this->owned($request, $organization);
        abort_if($member === $request->user()->id, 422, 'The owner cannot be removed.');
        DB::transaction(function () use ($workspace, $member) {
            Organization::whereKey($workspace->id)->lockForUpdate()->firstOrFail();
            $workspace->revokeInvitations($member);
            $removed = $workspace->members()->detach($member);
            if ($removed) {
                $this->notifications->record($workspace->id, $member, 'member_removed', 'membership:'.Str::uuid(), accountScope: true);
            }
            $conversations = Conversation::where('organization_id', $workspace->id);
            $shares = DB::table('conversation_shares')->where(function ($shares) use ($member, $conversations) {
                $shares->where('user_id', $member)->whereIn('conversation_id', (clone $conversations)->select('id'))
                    ->orWhereIn('conversation_id', (clone $conversations)->where('user_id', $member)->select('id'));
            });
            DB::table('conversation_share_events')->insertUsing(
                ['conversation_id', 'recipient_id', 'action', 'created_at'],
                (clone $shares)->select('conversation_id', 'user_id')->selectRaw('?, ?', ['revoked', now()]),
            );
            $change = (string) Str::uuid();
            foreach ((clone $shares)->where('user_id', '<>', $member)->select('user_id', 'conversation_id')->cursor() as $share) {
                $this->notifications->record($workspace->id, (int) $share->user_id, 'share_revoked',
                    "membership-share:$change:{$share->conversation_id}", conversation: (int) $share->conversation_id);
            }
            $shares->delete();
            DB::table('document_access_grants')->where('user_id', $member)
                ->whereIn('document_id', DB::table('documents')->select('id')->where('organization_id', $workspace->id))
                ->delete();
        }, attempts: 3);

        return response()->noContent();
    }

    private function owned(Request $request, string $id): Organization
    {
        return Organization::ownedBy($id, $request->user()->id)->firstOrFail();
    }
}
