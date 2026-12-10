<?php

namespace App\Http\Controllers;

use App\Models\Organization;
use App\Services\WorkspaceNotifications;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Http\Response;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Str;

class WorkspaceInvitationController extends Controller
{
    public function __construct(private readonly WorkspaceNotifications $notifications) {}

    public function store(Request $request, string $organization): JsonResponse
    {
        $data = $request->validate([
            'user_id' => ['required', 'integer', 'min:1'],
            'role' => ['required', 'in:member,manager'],
        ]);
        $token = Str::random(48);
        $expiry = now()->addDay();
        $id = DB::transaction(function () use ($request, $organization, $data, $token, $expiry) {
            $workspace = Organization::ownedBy($organization, $request->user()->id)->lockForUpdate()->firstOrFail();
            abort_unless(DB::table('users')->where('id', $data['user_id'])->exists(), 422, __('Use an existing account ID.'));
            abort_if($workspace->members()->where('users.id', $data['user_id'])->exists(), 409, __('This account already belongs to the workspace.'));
            $workspace->revokeInvitations((int) $data['user_id']);

            $invitation = DB::table('workspace_invitations')->insertGetId([
                'organization_id' => $workspace->id, 'recipient_id' => $data['user_id'], 'role' => $data['role'],
                'token_hash' => hash('sha256', $token), 'expires_at' => $expiry, 'created_at' => now(), 'updated_at' => now(),
            ]);
            $this->notifications->record($organization, (int) $data['user_id'], 'invitation_received',
                'invitation:'.$invitation, invitation: $invitation, accountScope: true);

            return $invitation;
        }, attempts: 3);

        return response()->json(['id' => $id, 'token' => $token, 'expires_at' => $expiry], 201)
            ->header('Cache-Control', 'private, no-store');
    }

    public function accept(Request $request): JsonResponse
    {
        $data = $request->validate(['token' => ['required', 'string', 'regex:/^[A-Za-z0-9]{48}$/D']]);
        $user = $request->user()->id;
        $hash = hash('sha256', $data['token']);
        $membership = DB::transaction(function () use ($user, $hash) {
            $query = DB::table('workspace_invitations')->where(['recipient_id' => $user, 'token_hash' => $hash])
                ->whereNull('accepted_at')->whereNull('revoked_at')->where('expires_at', '>', now());
            $invitation = $query->first();
            abort_unless($invitation, 404);
            $workspace = Organization::whereKey($invitation->organization_id)->lockForUpdate()->firstOrFail();
            abort_unless($query->where('expires_at', '>', now())->lockForUpdate()->first(), 404);
            abort_if($workspace->members()->where('users.id', $user)->exists(), 409, __('This account already belongs to the workspace.'));
            $workspace->members()->attach($user, ['role' => $invitation->role]);
            DB::table('workspace_invitations')->where('id', $invitation->id)->update(['accepted_at' => now(), 'updated_at' => now()]);
            $owner = $workspace->members()->wherePivot('role', 'owner')->value('users.id');
            if ($owner !== null) {
                $this->notifications->record($workspace->id, (int) $owner, 'invitation_accepted', 'accepted:'.$invitation->id);
            }

            return ['id' => $workspace->id, 'name' => $workspace->name, 'role' => $invitation->role];
        }, attempts: 3);

        return response()->json($membership);
    }

    public function revoke(Request $request, string $organization, int $invitation): Response
    {
        DB::transaction(function () use ($request, $organization, $invitation) {
            Organization::ownedBy($organization, $request->user()->id)->lockForUpdate()->firstOrFail();
            $changed = DB::table('workspace_invitations')->where(['organization_id' => $organization, 'id' => $invitation])
                ->whereNull('accepted_at')->whereNull('revoked_at')->update(['revoked_at' => now(), 'updated_at' => now()]);
            abort_unless($changed === 1, 404);
        });

        return response()->noContent();
    }
}
