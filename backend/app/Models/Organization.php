<?php

namespace App\Models;

use Illuminate\Database\Eloquent\Builder;
use Illuminate\Database\Eloquent\Concerns\HasUuids;
use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\Eloquent\Relations\BelongsToMany;
use Illuminate\Support\Facades\DB;

class Organization extends Model
{
    use HasUuids;

    protected $fillable = ['name', 'daily_chat_limit', 'allows_provider_processing', 'provider_model',
        'provider_daily_budget_microusd', 'provider_allowed_models'];

    protected $casts = ['allows_provider_processing' => 'boolean', 'provider_allowed_models' => 'array'];

    public static function ownedBy(string $organization, int $user): Builder
    {
        return self::whereKey($organization)->whereHas('members', fn ($query) => $query->where('users.id', $user)
            ->where('organization_members.role', 'owner'));
    }

    public function revokeInvitations(int $user): void
    {
        DB::table('workspace_invitations')->where(['organization_id' => $this->id, 'recipient_id' => $user])
            ->whereNull('accepted_at')->whereNull('revoked_at')->update(['revoked_at' => now(), 'updated_at' => now()]);
    }

    public function members(): BelongsToMany
    {
        return $this->belongsToMany(User::class, 'organization_members')->withPivot('role');
    }
}
