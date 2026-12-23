<?php

namespace App\Models;

use Illuminate\Database\Eloquent\Attributes\Scope;
use Illuminate\Database\Eloquent\Builder;
use Illuminate\Database\Eloquent\Collection;
use Illuminate\Database\Eloquent\Model;
use RuntimeException;

class Document extends Model
{
    public const SCREENING_POLICY = 'clamav-instream-v3';

    protected $guarded = ['id'];

    protected $hidden = ['path', 'sha256', 'index_generation', 'index_started_at', 'storage_disk',
        'screened_sha256', 'screened_generation', 'screened_version', 'screened_at', 'screening_policy', 'screening_signature_at', 'screening_revocation_pending'];

    protected $appends = ['screening_eligible'];

    protected $casts = ['restricted' => 'boolean', 'superseded_at' => 'datetime', 'expires_on' => 'date:Y-m-d',
        'tags' => 'array', 'index_generation' => 'integer', 'index_started_at' => 'datetime',
        'screened_at' => 'datetime'];

    public static function requiresScreening(): bool
    {
        return config('ai.screening_mode') !== 'synthetic-local' || ! config('ai.synthetic_screening_allowed');
    }

    public static function screeningContract(): array
    {
        return ['mode' => self::requiresScreening() ? 'required' : 'synthetic-local',
            'policy' => self::SCREENING_POLICY, 'receipt_max_age' => config('ai.receipt_max_age'),
            'signature_max_age' => config('ai.signature_max_age')];
    }

    public function getScreeningEligibleAttribute(): bool
    {
        if ($this->screening_state === 'unverified' && ! self::requiresScreening()) {
            return true;
        }

        return $this->screening_state === 'clean' && $this->sha256 !== null && $this->screened_sha256 === $this->sha256
            && $this->screened_version !== null && (int) $this->screened_version === (int) $this->version_number
            && $this->screened_generation !== null && (int) $this->screened_generation === $this->index_generation
            && $this->screening_policy === self::SCREENING_POLICY && $this->screening_signature_at !== null
            && $this->screened_at !== null && $this->screened_at <= now()
            && $this->screened_at > now()->subSeconds(config('ai.receipt_max_age'));
    }

    #[Scope]
    protected function screened(Builder $query): Builder
    {
        return $query->where(function (Builder $eligible): void {
            $eligible->where(fn (Builder $clean) => $clean->where('screening_state', 'clean')
                ->whereColumn('screened_sha256', 'sha256')->whereColumn('screened_version', 'version_number')
                ->whereColumn('screened_generation', 'index_generation')
                ->where('screening_policy', self::SCREENING_POLICY)->whereNotNull('screening_signature_at')
                ->where('screened_at', '<=', now())->where('screened_at', '>', now()->subSeconds(config('ai.receipt_max_age'))));
            if (! self::requiresScreening()) {
                $eligible->orWhere('screening_state', 'unverified');
            }
        });
    }

    /** @return array<string, null|string> */
    public static function resetScreening(string $state = 'pending'): array
    {
        return ['screening_state' => $state, 'screened_sha256' => null, 'screened_version' => null,
            'screened_generation' => null, 'screened_at' => null, 'screening_policy' => null, 'screening_signature_at' => null];
    }

    #[Scope]
    protected function retrievable(Builder $query): Builder
    {
        return $query->screened()->whereNull('superseded_at')->where('status', 'ready')->where('publication_state', 'published')
            ->where(fn (Builder $allowed) => $allowed->whereNull('expires_on')->orWhere('expires_on', '>=', now()->toDateString()));
    }

    public function archivePredecessor(Collection $versions): void
    {
        if ($this->supersedes_id === null || $this->superseded_at !== null) {
            return;
        }
        $previous = $versions->find($this->supersedes_id);
        if ($previous?->status !== 'ready' || $previous->superseded_at !== null) {
            throw new RuntimeException('Previous document version is unavailable.');
        }
        $previous->update(['superseded_at' => now()]);
    }

    public function family(): Builder
    {
        return $this->version_series === null
            ? self::whereKey($this->id)
            : self::where('version_series', $this->version_series)->where('organization_id', $this->organization_id)
                ->when($this->organization_id === null, fn (Builder $query) => $query->where('user_id', $this->user_id));
    }

    public function lockFamily(): Collection
    {
        // Only the oldest version starts without a series, so this lock preserves ascending order.
        $document = $this->version_series === null ? self::whereKey($this->id)->lockForUpdate()->firstOrFail() : $this;

        return $document->family()->orderBy('id')->lockForUpdate()->get();
    }
}
