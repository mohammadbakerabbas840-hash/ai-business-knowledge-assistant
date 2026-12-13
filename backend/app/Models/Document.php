<?php

namespace App\Models;

use Illuminate\Database\Eloquent\Attributes\Scope;
use Illuminate\Database\Eloquent\Builder;
use Illuminate\Database\Eloquent\Collection;
use Illuminate\Database\Eloquent\Model;
use RuntimeException;

class Document extends Model
{
    protected $guarded = ['id'];

    protected $hidden = ['path', 'sha256', 'index_generation', 'index_started_at', 'storage_disk'];

    protected $casts = ['restricted' => 'boolean', 'superseded_at' => 'datetime', 'expires_on' => 'date:Y-m-d',
        'tags' => 'array', 'index_generation' => 'integer', 'index_started_at' => 'datetime'];

    #[Scope]
    protected function retrievable(Builder $query): Builder
    {
        return $query->whereNull('superseded_at')->where('status', 'ready')->where('publication_state', 'published')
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
