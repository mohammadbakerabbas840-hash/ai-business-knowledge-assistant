<?php

namespace App\Services;

use App\Models\BusinessReport;
use App\Models\Conversation;
use App\Models\Document;
use App\Models\KnowledgeBase;
use Illuminate\Database\Eloquent\Builder;
use Illuminate\Http\Request;
use Illuminate\Support\Collection;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Str;

final readonly class Workspace
{
    public function __construct(public int $userId, public ?string $organizationId) {}

    public static function from(Request $request): self
    {
        $organizationId = $request->header('X-Organization-Id');
        abort_if($organizationId !== null && ! Str::isUuid($organizationId), 422, 'Invalid workspace.');
        $workspace = new self($request->user()->id, $organizationId === null ? null : strtolower($organizationId));
        $workspace->authorize();

        return $workspace;
    }

    public function authorize(bool $write = false, bool $lock = false): void
    {
        if ($this->organizationId === null) {
            return;
        }
        $membership = $this->membership();
        if ($lock) {
            $membership->lockForUpdate();
        }
        $role = $membership->value('role');
        abort_unless(in_array($role, ['owner', 'manager', 'member'], true), 404);
        abort_if($write && $role === 'member', 403, 'Your role cannot manage documents.');
    }

    private function membership(): \Illuminate\Database\Query\Builder
    {
        return DB::table('organization_members')->where([
            'organization_id' => $this->organizationId,
            'user_id' => $this->userId,
        ]);
    }

    private function managers(): \Illuminate\Database\Query\Builder
    {
        return $this->membership()->whereIn('role', ['owner', 'manager'])->selectRaw('1');
    }

    public function documents(): Builder
    {
        if ($this->organizationId === null) {
            return Document::whereNull('organization_id')->where('user_id', $this->userId);
        }

        return Document::where('documents.organization_id', $this->organizationId)
            ->whereExists($this->membership()->selectRaw('1'))
            ->where(fn ($query) => $query->where('publication_state', 'published')->orWhereExists($this->managers()))
            ->where(fn ($query) => $query->where('documents.restricted', false)
                ->orWhereExists($this->managers())
                ->orWhereExists(DB::table('document_access_grants')->selectRaw('1')
                    ->whereColumn('document_id', 'documents.id')->where('user_id', $this->userId)));
    }

    public function knowledgeBases(): Builder
    {
        $query = KnowledgeBase::where('organization_id', $this->organizationId);

        return $this->organizationId === null
            ? $query->where('user_id', $this->userId)
            : $query->whereExists($this->membership()->selectRaw('1'));
    }

    private function screenedDependency(string $table, bool $ready = false): \Illuminate\Database\Query\Builder
    {
        $source = $this->documents()->screened()->whereColumn('documents.id', $table.'.document_id');
        if (Document::requiresScreening()) {
            $source->whereColumn('documents.sha256', $table.'.source_sha256')
                ->whereColumn('documents.version_number', $table.'.source_version');
        }
        if ($ready) {
            $source->where('status', 'ready');
        }

        return $source->selectRaw('1')->toBase();
    }

    public function conversations(): Builder
    {
        $query = Conversation::where('user_id', $this->userId)->where('organization_id', $this->organizationId);
        $visibleDocuments = $this->screenedDependency('conversation_documents');
        if (Document::requiresScreening()) {
            $query->where('tracks_access', true);
        }
        if ($this->organizationId === null) {
            if (! Document::requiresScreening()) {
                return $query;
            }

            return $query->whereNotExists(DB::table('conversation_documents')->selectRaw('1')
                ->whereColumn('conversation_id', 'conversations.id')->whereNotExists($visibleDocuments));
        }

        return $query
            ->whereExists($this->membership()->selectRaw('1'))
            ->where(fn ($history) => $history->where('tracks_access', true)
                ->orWhereExists($this->managers())
                ->orWhereExists(DB::table('organizations')->selectRaw('1')
                    ->where('id', $this->organizationId)->where('restricted_history', false)))
            ->whereNotExists(DB::table('conversation_documents')->selectRaw('1')
                ->whereColumn('conversation_id', 'conversations.id')->whereNotExists($visibleDocuments));
    }

    public function sharedConversations(): Builder
    {
        abort_if($this->organizationId === null, 404);
        $visible = $this->screenedDependency('conversation_documents', ready: true);

        return Conversation::query()->where('conversations.organization_id', $this->organizationId)
            ->where('tracks_access', true)
            ->whereExists($this->membership()->selectRaw('1'))
            ->whereExists(DB::table('organization_members')->selectRaw('1')
                ->where('organization_id', $this->organizationId)->whereColumn('user_id', 'conversations.user_id'))
            ->join('conversation_shares', 'conversation_shares.conversation_id', '=', 'conversations.id')
            ->where('conversation_shares.user_id', $this->userId)
            ->whereNotExists(DB::table('conversation_documents')->selectRaw('1')
                ->whereColumn('conversation_id', 'conversations.id')->whereNotExists($visible));
    }

    public function canDiscussConversation(Conversation $thread): bool
    {
        if ($thread->user_id === $this->userId) {
            return $this->conversations()->whereKey($thread->id)->exists();
        }

        return $this->sharedConversations()->where('conversations.id', $thread->id)
            ->whereColumn('conversation_shares.title', 'conversations.title')
            ->where('conversation_shares.through_message_id', $thread->messages()->reorder()->max('id'))
            ->exists();
    }

    public function lockConversationSources(Conversation $thread): Collection
    {
        $ids = DB::table('conversation_documents')->where('conversation_id', $thread->id)->pluck('document_id');
        Document::where('organization_id', $this->organizationId)->whereIn('id', $ids)
            ->orderBy('id')->lockForUpdate()->pluck('id');

        return $ids;
    }

    public function hasTrackedEvidence(iterable $messages, Collection $ids): bool
    {
        $tracked = array_fill_keys($ids->all(), true);
        foreach ($messages as $message) {
            $context = $message->context_document_ids ?? [];
            $sources = $message->sources ?? [];
            if (! is_array($context) || ! is_array($sources)) {
                return false;
            }
            foreach ([...$context, ...array_map(fn ($source) => is_array($source) ? ($source['document_id'] ?? null) : null, $sources)] as $id) {
                if ((! is_int($id) && ! is_string($id)) || ! isset($tracked[$id])) {
                    return false;
                }
            }
        }

        return true;
    }

    public static function literalSearch(string $term): string
    {
        return '%'.strtr(mb_strtolower(trim($term)), ['!' => '!!', '%' => '!%', '_' => '!_']).'%';
    }

    public function searchConversations(string $term): Builder
    {
        $pattern = self::literalSearch($term);

        return $this->conversations()->where(fn ($matches) => $matches
            ->whereRaw("LOWER(title) LIKE ? ESCAPE '!'", [$pattern])
            ->orWhereHas('messages', fn ($messages) => $messages->whereRaw("LOWER(content) LIKE ? ESCAPE '!'", [$pattern])));
    }

    public function indexOwner(): string
    {
        return self::indexNamespace($this->userId, $this->organizationId);
    }

    public function reports(): Builder
    {
        $sources = DB::table('business_report_documents')->selectRaw('1')
            ->whereColumn('business_report_id', 'business_reports.id');

        return BusinessReport::where('user_id', $this->userId)->where('organization_id', $this->organizationId)
            ->when(Document::requiresScreening(), fn (Builder $query) => $query->whereExists(clone $sources))
            ->whereNotExists($sources->whereNotExists($this->screenedDependency('business_report_documents')));
    }

    public static function indexNamespace(int $userId, ?string $organizationId): string
    {
        return $organizationId === null ? (string) $userId : 'org-'.$organizationId;
    }
}
