<?php

namespace Tests\Feature;

use App\Jobs\IndexDocument;
use App\Models\BusinessReport;
use App\Models\Conversation;
use App\Models\Document;
use App\Models\User;
use App\Services\AiService;
use App\Services\DocumentStorage;
use Aws\Command;
use Aws\Exception\AwsException;
use GuzzleHttp\Psr7\Response;
use Illuminate\Filesystem\FilesystemAdapter;
use Illuminate\Foundation\Testing\RefreshDatabase;
use Illuminate\Http\UploadedFile;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Facades\Queue;
use Illuminate\Support\Facades\Storage;
use Illuminate\Support\Str;
use Laravel\Sanctum\Sanctum;
use League\Flysystem\UnableToCheckFileExistence;
use RuntimeException;
use Tests\TestCase;

class KnowledgeApiTest extends TestCase
{
    use RefreshDatabase;

    public function test_qualification_only_attests_current_operator_and_approved_scope(): void
    {
        $operator = User::factory()->create();
        $member = User::factory()->create();
        Sanctum::actingAs($operator);
        $organization = $this->postJson('/api/organizations', ['name' => 'Synthetic qualification'])->assertCreated()->json('id');
        $other = $this->postJson('/api/organizations', ['name' => 'Other synthetic workspace'])->assertCreated()->json('id');
        $this->postJson('/api/organizations/'.$organization.'/members', ['user_id' => $member->id, 'role' => 'member'])->assertNoContent();
        $models = ['gpt-4.1-mini', 'gemini/gemini-3.1-flash-lite'];
        sort($models, SORT_STRING);
        DB::table('organizations')->whereIn('id', [$organization, $other])->update([
            'allows_provider_processing' => true, 'provider_daily_budget_microusd' => 30000,
            'daily_chat_limit' => 4, 'provider_allowed_models' => json_encode($models),
        ]);
        $operator->forceFill(['allows_provider_processing' => true])->save();
        $digest = hash('sha256', 'Synthetic qualification fixture.');
        $doc = Document::create(['user_id' => $operator->id, 'organization_id' => $organization,
            'name' => 'synthetic.txt', 'path' => 'synthetic.txt', 'sha256' => $digest, 'status' => 'ready']);
        $wrong = Document::create(['user_id' => $operator->id, 'organization_id' => $organization,
            'name' => 'other.txt', 'path' => 'other.txt', 'status' => 'ready']);
        config(['ai.qualification' => ['only' => true, 'organization' => $organization, 'operator' => $operator->id,
            'document' => $doc->id, 'sha256' => $digest, 'models' => implode(',', $models)]]);
        $fingerprint = hash('sha256', implode(',', [$organization, $operator->id, $doc->id, $digest, ...$models]));
        $remoteScope = $fingerprint;
        Http::fake([
            '*/qualification' => function () use (&$remoteScope) {
                return Http::response(['scope' => $remoteScope, 'mode' => 'provider', 'reindex_used' => false]);
            },
            '*/chat' => Http::response(['answer' => 'Synthetic answer.', 'model' => 'gpt-4.1-mini', 'sources' => []]),
        ]);
        $headers = ['X-Organization-Id' => $organization, 'X-Qualification-Scope' => $fingerprint,
            'X-Qualification-Operator' => (string) $operator->id];
        $question = ['question' => 'Draft a synthetic introduction.', 'document_ids' => []];
        $ai = app(AiService::class);
        foreach ([(string) $operator->id, 'org-'.$other] as $workspace) {
            $this->assertSame('false', $ai->providerPolicy($workspace, $operator->id)['X-Allow-Provider']);
        }
        Sanctum::actingAs($member);
        $this->postJson('/api/chat', $question, $headers)->assertOk();
        Http::assertSent(fn ($request) => str_ends_with($request->url(), '/chat')
            && $request->hasHeader('X-Allow-Provider', 'false') && ! $request->hasHeader('X-Qualification-Operator'));
        Sanctum::actingAs($operator);
        $this->assertSame('false', $ai->providerPolicy('org-'.$organization, $operator->id, [$wrong->id])['X-Allow-Provider']);
        $this->postJson('/api/chat', $question, $headers)->assertOk();
        Http::assertSent(fn ($request) => str_ends_with($request->url(), '/chat')
            && $request->hasHeader('X-Qualification-Scope', $fingerprint)
            && $request->hasHeader('X-Qualification-Operator', (string) $operator->id));
        $this->postJson('/api/documents', ['supersedes_id' => $doc->id], $headers)->assertForbidden();
        $this->postJson('/api/documents', [], $headers)->assertForbidden();
        $this->putJson('/api/user/provider-policy', ['allows_provider_processing' => true])->assertForbidden();
        $this->putJson('/api/organizations/'.$organization.'/limits', ['daily_chat_limit' => 9])->assertForbidden();
        $this->deleteJson('/api/organizations/'.$organization.'/members/'.$member->id, [], $headers)->assertForbidden();
        $this->putJson('/api/organizations/'.$organization.'/provider-policy', [
            'allows_provider_processing' => true, 'provider_daily_budget_microusd' => 100000,
        ])->assertForbidden();
        $this->putJson('/api/organizations/'.$organization.'/provider-policy', [
            'allows_provider_processing' => true, 'provider_daily_budget_microusd' => null,
        ])->assertForbidden();
        $this->postJson('/api/documents/'.$wrong->id.'/retry', [], $headers)->assertForbidden();
        $doc->update(['sha256' => str_repeat('0', 64)]);
        $this->postJson('/api/documents/'.$doc->id.'/retry', [], $headers)->assertForbidden();
        $this->assertSame('false', $ai->providerPolicy('org-'.$organization, $operator->id, [$doc->id])['X-Allow-Provider']);
        $remoteScope = 'unmatched';
        $before = Http::recorded()->count();
        $this->postJson('/api/chat', $question, $headers)->assertServiceUnavailable();
        Http::assertSentCount($before + 1);
        config(['ai.qualification.sha256' => null]);
        $this->postJson('/api/chat', $question, $headers)->assertServiceUnavailable();
    }

    public function test_qualification_does_not_attest_jobs_queued_before_the_approved_retry(): void
    {
        Storage::fake('local');
        $operator = User::factory()->create();
        Sanctum::actingAs($operator);
        $organization = $this->postJson('/api/organizations', ['name' => 'Synthetic qualification'])->assertCreated()->json('id');
        $models = ['gemini/gemini-3.1-flash-lite', 'gpt-4.1-mini'];
        DB::table('organizations')->where('id', $organization)->update([
            'allows_provider_processing' => true, 'provider_daily_budget_microusd' => 30000,
            'daily_chat_limit' => 4, 'provider_allowed_models' => json_encode($models),
        ]);
        $content = 'Synthetic qualification fixture.';
        $digest = hash('sha256', $content);
        Storage::disk('local')->put('synthetic.txt', $content);
        $doc = Document::create(['user_id' => $operator->id, 'organization_id' => $organization,
            'name' => 'synthetic.txt', 'path' => 'synthetic.txt', 'sha256' => $digest, 'status' => 'pending']);
        config(['ai.qualification' => ['only' => true, 'organization' => $organization, 'operator' => $operator->id,
            'document' => $doc->id, 'sha256' => $digest, 'models' => implode(',', $models)]]);
        $scope = hash('sha256', implode(',', [$organization, $operator->id, $doc->id, $digest, ...$models]));
        Http::fake([
            '*/documents' => Http::response([], 403),
            '*/qualification' => Http::response(['scope' => $scope, 'mode' => 'local', 'utc_day' => '2026-12-15',
                'reserved_microusd' => 0, 'chat_attempts' => 0, 'reindex_used' => false]),
        ]);
        try {
            (new IndexDocument($doc->id, 0, $operator->id))->handle(app(AiService::class));
            $this->fail('An unmarked job must be denied provider processing.');
        } catch (RuntimeException $error) {
            $this->assertSame('Document indexing failed.', $error->getMessage());
        }
        Http::assertSent(fn ($request) => $request->hasHeader('X-Allow-Provider', 'false')
            && ! $request->hasHeader('X-Qualification-Reindex'));
        $this->assertSame('failed', $doc->fresh()->status);
        $this->artisan('providers:qualification-inventory')
            ->expectsOutputToContain('"sha256_matches": true')
            ->expectsOutputToContain('"remaining_chat_attempts": 4')
            ->assertSuccessful();
    }

    public function test_personal_provider_policy_uses_current_authenticated_consent_and_budget(): void
    {
        $user = User::factory()->create();
        $other = User::factory()->create();
        Sanctum::actingAs($user);
        Http::fake(['*/chat' => Http::response(['answer' => 'Synthetic answer.', 'model' => 'local-router', 'sources' => []])]);
        $headers = ['X-Personal-Provider-Consent' => 'true', 'X-Provider-Daily-Budget' => '900000'];
        $this->postJson('/api/chat', ['question' => 'Hello', 'document_ids' => []], $headers)->assertOk();
        Http::assertSent(fn ($request) => $request->hasHeader('X-Personal-Provider-Consent', 'false')
            && ! $request->hasHeader('X-Provider-Daily-Budget'));

        $this->putJson('/api/user/provider-policy', ['allows_provider_processing' => true, 'provider_daily_budget_microusd' => 5000,
            'user_id' => $other->id])->assertOk()->assertJsonPath('allows_provider_processing', true);
        $this->assertFalse($other->fresh()->allows_provider_processing);
        $this->postJson('/api/chat', ['question' => 'Hello', 'document_ids' => []], $headers)->assertOk();
        Http::assertSent(fn ($request) => $request->hasHeader('X-Personal-Provider-Consent', 'true')
            && $request->hasHeader('X-Provider-Daily-Budget', '5000'));
        $this->putJson('/api/user/provider-policy', ['allows_provider_processing' => false])->assertOk();
        $this->postJson('/api/chat', ['question' => 'Hello', 'document_ids' => []], $headers)->assertOk();
        $this->assertTrue(Http::recorded()->last()[0]->hasHeader('X-Personal-Provider-Consent', 'false'));
    }

    public function test_library_reports_reindex_requirement_without_changing_original_document_status(): void
    {
        $user = User::factory()->create();
        Sanctum::actingAs($user);
        $document = Document::create(['user_id' => $user->id, 'name' => 'synthetic.txt', 'path' => 'synthetic.txt', 'status' => 'ready']);
        Http::fake(['*/index/status' => Http::response(['documents' => (object) []])]);
        $this->getJson('/api/documents?verify_index=1')->assertOk()->assertJsonPath('data.0.index_compatibility', 'reindex_required');
        $this->assertSame('ready', $document->fresh()->status);
        Sanctum::actingAs(User::factory()->create());
        $this->getJson('/api/documents/'.$document->id.'?verify_index=1')->assertNotFound();
        Http::assertSentCount(1);
    }

    public function test_index_job_prevents_external_ingestion_after_requester_loses_membership(): void
    {
        $owner = User::factory()->create();
        $requester = User::factory()->create();
        Sanctum::actingAs($owner);
        $organization = $this->postJson('/api/organizations', ['name' => 'Synthetic indexing workspace'])->assertCreated()->json('id');
        $this->postJson('/api/organizations/'.$organization.'/members', ['user_id' => $requester->id, 'role' => 'manager'])
            ->assertNoContent();
        $document = Document::create(['user_id' => $owner->id, 'organization_id' => $organization,
            'name' => 'synthetic.txt', 'path' => 'synthetic.txt', 'status' => 'pending']);
        DB::table('organization_members')->where('organization_id', $organization)->where('user_id', $requester->id)->delete();
        Http::fake();
        try {
            (new IndexDocument($document->id, 0, $requester->id))->handle(app(AiService::class));
            $this->fail('A revoked requester must not reach ingestion.');
        } catch (RuntimeException $error) {
            $this->assertSame('Document indexing failed.', $error->getMessage());
        }
        Http::assertNothingSent();
        $this->assertSame('failed', $document->fresh()->status);
        $this->assertSame('The user who requested indexing no longer has access.', $document->fresh()->error);
    }

    public function test_conversations_can_be_renamed_only_while_owned_and_accessible(): void
    {
        $owner = User::factory()->create();
        $member = User::factory()->create();
        Sanctum::actingAs($owner);
        $organization = $this->postJson('/api/organizations', ['name' => 'Rename workspace'])->assertCreated()->json('id');
        $this->postJson('/api/organizations/'.$organization.'/members', ['user_id' => $member->id, 'role' => 'member'])
            ->assertNoContent();
        $headers = ['X-Organization-Id' => $organization];
        $document = Document::create(['user_id' => $owner->id, 'organization_id' => $organization, 'name' => 'policy.txt',
            'path' => 'policy.txt', 'status' => 'ready', 'restricted' => true]);
        $thread = Conversation::create(['user_id' => $member->id, 'organization_id' => $organization, 'title' => 'Old title',
            'tracks_access' => true]);
        DB::table('conversation_documents')->insert(['conversation_id' => $thread->id, 'document_id' => $document->id]);
        DB::table('document_access_grants')->insert(['document_id' => $document->id, 'user_id' => $member->id]);
        $path = '/api/conversations/'.$thread->id;
        $this->patchJson($path, ['title' => 'Attempt from owner'], $headers)->assertNotFound();
        Sanctum::actingAs($member);
        $this->patchJson($path, ['title' => 'Wrong workspace'])->assertNotFound();
        $this->patchJson($path, ['title' => str_repeat('x', 101)], $headers)->assertUnprocessable();
        $this->patchJson($path, ['title' => 'Renamed policy review'], $headers)
            ->assertOk()->assertExactJson(['id' => $thread->id, 'title' => 'Renamed policy review']);
        $this->getJson('/api/conversations?q=Renamed', $headers)->assertJsonPath('data.0.id', $thread->id);
        DB::table('document_access_grants')->where('document_id', $document->id)->delete();
        $this->patchJson($path, ['title' => 'After revocation'], $headers)->assertNotFound();
        $this->assertSame('Renamed policy review', $thread->fresh()->title);
    }

    public function test_provider_policy_is_owner_controlled_and_client_headers_are_ignored(): void
    {
        $owner = User::factory()->create();
        $member = User::factory()->create();
        Sanctum::actingAs($owner);
        $organization = $this->postJson('/api/organizations', ['name' => 'Provider policy'])->assertCreated()->json('id');
        $base = '/api/organizations/'.$organization;
        $headers = ['X-Organization-Id' => $organization, 'X-Allow-Provider' => 'true', 'X-Required-Model' => 'forged-model'];
        $this->postJson($base.'/members', ['user_id' => $member->id, 'role' => 'member'])->assertNoContent();
        Http::fake([
            '*/models' => Http::response([['id' => 'approved-model', 'label' => 'Approved model']]),
            '*/chat' => Http::response(['answer' => 'Hello.', 'model' => 'local-router', 'sources' => []]),
        ]);
        Sanctum::actingAs($member);
        $this->putJson($base.'/provider-policy', ['allows_provider_processing' => true])->assertNotFound();
        $this->postJson('/api/chat', ['question' => 'Hello', 'document_ids' => []], $headers)->assertOk();
        Http::assertSent(fn ($request) => $request->hasHeader('X-Allow-Provider', 'false') && ! $request->hasHeader('X-Required-Model'));
        Sanctum::actingAs($owner);
        $this->putJson($base.'/provider-policy', ['allows_provider_processing' => true, 'provider_model' => 'unknown-model'])->assertUnprocessable();
        $this->putJson($base.'/provider-policy', ['allows_provider_processing' => true, 'provider_model' => 'approved-model'])
            ->assertOk()->assertJsonPath('provider_model', 'approved-model');
        Sanctum::actingAs($member);
        $this->postJson('/api/chat', ['question' => 'Hello', 'document_ids' => []], $headers)->assertOk();
        Http::assertSent(fn ($request) => $request->hasHeader('X-Allow-Provider', 'true')
            && $request->hasHeader('X-Required-Model', 'approved-model'));
    }

    public function test_workspace_search_returns_only_visible_items_and_treats_wildcards_literally(): void
    {
        $owner = User::factory()->create();
        $member = User::factory()->create();
        Sanctum::actingAs($owner);
        $organization = $this->postJson('/api/organizations', ['name' => 'Search fixture'])->assertCreated()->json('id');
        $headers = ['X-Organization-Id' => $organization];
        $this->postJson('/api/organizations/'.$organization.'/members', ['user_id' => $member->id, 'role' => 'member'])->assertNoContent();
        $base = $this->postJson('/api/knowledge-bases', ['name' => 'Travel policies', 'department' => '50%', 'requires_approval' => false], $headers)
            ->assertCreated()->json('id');
        $shared = Document::create(['user_id' => $owner->id, 'organization_id' => $organization, 'name' => '50% cap.txt',
            'path' => 'shared', 'status' => 'ready']);
        $restricted = Document::create(['user_id' => $owner->id, 'organization_id' => $organization, 'name' => '50% confidential.txt',
            'path' => 'private', 'status' => 'ready', 'restricted' => true]);
        Document::create(['user_id' => $owner->id, 'organization_id' => $organization, 'name' => '501.txt', 'path' => 'wildcard', 'status' => 'ready']);
        Document::create(['user_id' => $owner->id, 'organization_id' => $organization, 'name' => '50% draft.txt',
            'path' => 'draft', 'status' => 'ready', 'publication_state' => 'draft']);
        Conversation::create(['user_id' => $owner->id, 'organization_id' => $organization, 'title' => '50% private thread']);
        $thread = Conversation::create(['user_id' => $member->id, 'organization_id' => $organization, 'title' => 'Member thread', 'tracks_access' => true]);
        $thread->messages()->create(['role' => 'user', 'content' => 'What is the 50% cap?']);
        DB::table('conversation_documents')->insert(['conversation_id' => $thread->id, 'document_id' => $restricted->id]);
        $report = BusinessReport::create(['user_id' => $member->id, 'organization_id' => $organization, 'title' => '50% report',
            'template' => 'policy', 'model' => 'local-excerpts', 'body' => 'Private body', 'sources' => []]);
        DB::table('business_report_documents')->insert(['business_report_id' => $report->id, 'document_id' => $shared->id]);

        Sanctum::actingAs($member);
        $this->postJson('/api/search', ['query' => '50%'], $headers)->assertOk()
            ->assertJsonCount(1, 'documents')->assertJsonPath('documents.0.id', $shared->id)
            ->assertJsonPath('knowledge_bases.0.id', $base)->assertJsonCount(0, 'conversations')
            ->assertJsonPath('reports.0.id', $report->id)->assertJsonMissingPath('reports.0.body');
        $this->postJson('/api/search', ['query' => '50%'])->assertOk()->assertJsonCount(0, 'documents');
    }

    public function test_saved_reports_keep_sources_private_and_are_blocked_when_documents_are_removed(): void
    {
        $owner = User::factory()->create();
        Sanctum::actingAs($owner);
        $document = Document::create(['user_id' => $owner->id, 'name' => 'policy.txt', 'path' => 'policy', 'status' => 'ready']);
        Http::fake([
            '*/chat' => Http::response(['answer' => 'Synthetic report [1].', 'model' => 'local-excerpts', 'sources' => [[
                'id' => 1, 'document_id' => (string) $document->id, 'location' => 'page 2', 'excerpt' => 'Synthetic source.',
            ]]]),
            '*/reports/docx' => Http::response("PK\x03\x04test response", 200, ['Content-Type' => AiService::DOCX]),
        ]);
        $response = $this->postJson('/api/reports', ['template' => 'executive', 'document_ids' => [$document->id]])
            ->assertCreated()->assertJsonPath('sources.0.name', 'policy.txt');
        $path = '/api/reports/'.$response->json('id');
        $this->putJson($path, ['title' => 'Reviewed fixture', 'body' => 'Edited words.'])->assertOk();
        $this->get($path.'/docx')->assertOk()->assertHeader('Content-Type', AiService::DOCX);
        Http::assertSent(fn ($request) => str_ends_with($request->url(), '/reports/docx') && $request['edited'] === true);
        Sanctum::actingAs(User::factory()->create());
        $this->get($path.'/docx')->assertNotFound();
        Sanctum::actingAs($owner);
        $document->delete();
        $this->getJson('/api/reports')->assertJsonCount(0, 'data');
        $this->get($path.'/docx')->assertNotFound();
    }

    public function test_readiness_correlates_requests_and_does_not_expose_upstream_details(): void
    {
        Http::fake(['*/ready' => Http::sequence()->push(['status' => 'ready', 'quarantine' => Document::screeningContract()], 200, ['X-Knowledge-Protocol' => '2'])->push(['detail' => 'Private host'], 503)]);
        $healthy = $this->getJson('/api/readiness')->assertOk()->assertExactJson(['status' => 'ready']);
        $id = $healthy->headers->get('X-Request-Id');
        $this->assertNotEmpty($id);
        Http::assertSent(fn ($request) => $request->hasHeader('X-Request-Id', $id));
        $this->getJson('/api/readiness')->assertStatus(503)->assertExactJson(['status' => 'unavailable']);
    }

    public function test_readiness_rejects_a_successful_non_health_response_and_incompatible_protocol(): void
    {
        Http::fake(['*/ready' => Http::sequence()
            ->push('<html>Wrong upstream</html>', 200)
            ->push(['status' => 'ready'], 200, ['X-Knowledge-Protocol' => '99'])
            ->push(['status' => 'ready', 'quarantine' => Document::screeningContract()], 200, ['X-Knowledge-Protocol' => '2'])]);

        $this->getJson('/api/readiness')->assertStatus(503)->assertExactJson(['status' => 'unavailable']);
        $this->getJson('/api/readiness')->assertStatus(503)->assertExactJson(['status' => 'unavailable']);
        $this->getJson('/api/readiness')->assertOk();
    }

    public function test_release_detects_protocol_mismatch_and_reports_only_safe_metadata(): void
    {
        config(['app.release_revision' => 'aabbccd']);
        Http::fake(['*/version' => Http::sequence()
            ->push(['revision' => 'aabbccd', 'protocol' => '2', 'quarantine' => Document::screeningContract()])
            ->push(['revision' => 'synthetic-secret', 'protocol' => '2', 'token' => 'synthetic-secret'])]);

        $this->getJson('/api/release')->assertOk()->assertExactJson([
            'status' => 'compatible',
            'services' => [
                'laravel' => ['revision' => 'aabbccd', 'protocol' => '2'],
                'fastapi' => ['revision' => 'aabbccd', 'protocol' => '2'],
            ],
        ]);
        $this->getJson('/api/release')->assertStatus(503)->assertJsonPath('status', 'incompatible')
            ->assertJsonPath('services.fastapi.revision', 'unidentified')->assertDontSee('synthetic-secret');
    }

    public function test_release_does_not_contact_an_ai_origin_containing_credentials_or_a_path(): void
    {
        Http::fake();
        config(['ai.url' => 'https://synthetic-user:synthetic-secret@example.test/service']);

        $this->getJson('/api/release')->assertStatus(503)->assertJsonPath('status', 'unavailable')->assertDontSee('synthetic-secret');
        Http::assertNothingSent();
    }

    public function test_cross_origin_preflight_has_no_access_control_allow_origin_header(): void
    {
        $response = $this->call('OPTIONS', '/api/chat', server: [
            'HTTP_ORIGIN' => 'https://unrelated.invalid',
            'HTTP_ACCESS_CONTROL_REQUEST_METHOD' => 'POST',
        ]);

        $response->assertHeaderMissing('Access-Control-Allow-Origin');
    }

    public function test_workspace_invites_are_account_bound_expiring_and_revocable(): void
    {
        $owner = User::factory()->create();
        $member = User::factory()->create();
        $wrongAccount = User::factory()->create();
        Sanctum::actingAs($owner);
        $organization = $this->postJson('/api/organizations', ['name' => 'Invite fixture'])->assertCreated()->json('id');
        $prefix = '/api/organizations/'.$organization;
        $issue = fn () => $this->postJson($prefix.'/invitations', ['user_id' => $member->id, 'role' => 'member'])->assertCreated()->json();
        $first = $issue();
        $this->assertDatabaseMissing('workspace_invitations', ['token_hash' => $first['token']]);
        Sanctum::actingAs($wrongAccount);
        $this->postJson('/api/workspace-invitations/accept', ['token' => $first['token']])->assertNotFound();
        Sanctum::actingAs($owner);
        $this->deleteJson($prefix.'/invitations/'.$first['id'])->assertNoContent();
        $second = $issue();
        $this->travel(25)->hours();
        Sanctum::actingAs($member);
        $this->postJson('/api/workspace-invitations/accept', ['token' => $first['token']])->assertNotFound();
        $this->postJson('/api/workspace-invitations/accept', ['token' => $second['token']])->assertNotFound();
        Sanctum::actingAs($owner);
        $third = $issue();
        Sanctum::actingAs($member);
        $this->postJson('/api/workspace-invitations/accept', ['token' => $third['token']])
            ->assertOk()->assertJsonPath('id', $organization);
        $this->postJson('/api/workspace-invitations/accept', ['token' => $third['token']])->assertNotFound();
    }

    public function test_reviewers_see_explicit_feedback_without_private_conversation_content(): void
    {
        $owner = User::factory()->create();
        $member = User::factory()->create();
        Sanctum::actingAs($owner);
        $organization = $this->postJson('/api/organizations', ['name' => 'Feedback workspace'])->assertCreated()->json('id');
        $headers = ['X-Organization-Id' => $organization];
        $this->postJson('/api/organizations/'.$organization.'/members', ['user_id' => $member->id, 'role' => 'member'])->assertNoContent();
        $thread = Conversation::create(['user_id' => $member->id, 'organization_id' => $organization, 'title' => 'Private thread']);
        $answer = $thread->messages()->create(['role' => 'assistant', 'content' => 'Private answer.']);
        $url = '/api/conversations/'.$thread->id.'/messages/'.$answer->id.'/feedback';
        $draft = ['rating' => 'unhelpful', 'category' => 'citation', 'note' => 'Shared note',
            'suggested_question' => 'Synthetic question?', 'expected_answer' => 'Synthetic answer.'];
        $this->putJson($url, $draft, $headers)->assertNotFound();
        Sanctum::actingAs($member);
        $this->putJson($url, $draft, $headers)->assertOk();
        $this->getJson('/api/feedback', $headers)->assertForbidden();
        Sanctum::actingAs($owner);
        $response = $this->getJson('/api/feedback', $headers)->assertOk()->assertJsonPath('data.0.note', 'Shared note');
        $this->assertStringNotContainsString('Private answer', $response->getContent());
        $id = $response->json('data.0.id');
        $this->getJson('/api/feedback/evaluation-candidates', $headers)->assertJsonCount(0, 'data');
        $this->patchJson('/api/feedback/'.$id, ['status' => 'accepted'])->assertNotFound();
        $this->patchJson('/api/feedback/'.$id, ['status' => 'accepted'], $headers)->assertOk();
        $this->getJson('/api/feedback/evaluation-candidates', $headers)
            ->assertJsonPath('data.0.expected_answer', 'Synthetic answer.');
        Sanctum::actingAs($member);
        $this->deleteJson('/api/conversations/'.$thread->id, [], $headers)->assertNoContent();
        $this->assertDatabaseMissing('answer_feedback', ['id' => $id]);
    }

    public function test_workspace_limit_blocks_provider_calls_and_usage_reports_actual_tokens(): void
    {
        config(['ai.daily_chat_limit' => 1, 'ai.generation_rates' => [
            'fixture-model' => ['input' => 1_000_000, 'output' => 2_000_000],
        ]]);
        Sanctum::actingAs(User::factory()->create());
        Http::fake(['*/chat' => Http::response([
            'answer' => 'Fixture answer.', 'model' => 'fixture-model', 'sources' => [],
            'usage' => ['prompt_tokens' => 5, 'completion_tokens' => 4, 'total_tokens' => 9],
            'routing' => ['intent' => 'knowledge', 'reason' => 'document_lookup', 'outcome' => 'answered', 'latency_ms' => 0.1],
        ])]);
        $payload = ['question' => 'Help?', 'document_ids' => []];
        $this->postJson('/api/chat', $payload)->assertOk();
        $this->postJson('/api/chat', $payload)->assertStatus(429);
        Http::assertSentCount(1);
        $this->getJson('/api/analytics?days=7')->assertOk()
            ->assertJsonPath('requests', 1)->assertJsonPath('generation_tokens', 9)
            ->assertJsonPath('estimated_generation_cost_microusd', 13)->assertJsonPath('intents.0.intent', 'knowledge');
        Sanctum::actingAs(User::factory()->create());
        $this->getJson('/api/analytics?days=7')->assertOk()
            ->assertJsonPath('requests', 0)->assertJsonPath('estimated_generation_cost_microusd', null);
    }

    public function test_organization_usage_limits_and_analytics_require_the_right_role(): void
    {
        $owner = User::factory()->create();
        $member = User::factory()->create();
        Sanctum::actingAs($owner);
        $organization = $this->postJson('/api/organizations', ['name' => 'Usage fixture'])->assertCreated()->json('id');
        $prefix = '/api/organizations/'.$organization;
        $headers = ['X-Organization-Id' => $organization];
        $this->putJson($prefix.'/limits', ['daily_chat_limit' => 1])->assertOk();
        $this->postJson($prefix.'/members', ['user_id' => $member->id, 'role' => 'member'])->assertNoContent();
        Http::fake(['*/chat' => Http::response(['answer' => 'Hello.', 'model' => 'local-router', 'sources' => []])]);
        Sanctum::actingAs($member);
        $this->putJson($prefix.'/limits', ['daily_chat_limit' => 0])->assertNotFound();
        $this->getJson('/api/analytics', $headers)->assertForbidden();
        $this->postJson('/api/chat', ['question' => 'Hello', 'document_ids' => []], $headers)->assertOk();
        Sanctum::actingAs($owner);
        $this->postJson('/api/chat', ['question' => 'Hello', 'document_ids' => []], $headers)->assertStatus(429);
        $this->getJson('/api/analytics', $headers)->assertJsonPath('requests', 1)->assertJsonPath('active_users', 1);
        $this->getJson('/api/analytics')->assertJsonPath('requests', 0);
    }

    public function test_reviewed_revision_only_replaces_current_document_after_publication(): void
    {
        Queue::fake();
        Storage::fake('local');
        $owner = User::factory()->create();
        Sanctum::actingAs($owner);
        $base = $this->postJson('/api/knowledge-bases', [
            'name' => 'Policies', 'department' => 'People', 'requires_approval' => true,
        ])->assertCreated()->json('id');
        $original = $this->postJson('/api/documents', [
            'file' => UploadedFile::fake()->createWithContent('policy.txt', 'Leave is 20 days.'), 'knowledge_base_id' => $base,
        ])->assertAccepted()->assertJsonPath('publication_state', 'draft')->json('id');
        Http::fake(['*/documents' => Http::response(['chunks' => 1])]);
        (new IndexDocument($original))->handle(app(AiService::class));
        $this->postJson('/api/chat', ['question' => 'Leave?', 'document_ids' => [$original]])->assertUnprocessable();
        $this->postJson('/api/documents/'.$original.'/publish')->assertOk()->assertJsonPath('publication_state', 'published');
        $revision = $this->postJson('/api/documents', [
            'file' => UploadedFile::fake()->createWithContent('policy.txt', 'Leave is 25 days.'), 'supersedes_id' => $original,
        ])->assertAccepted()->assertJsonPath('knowledge_base_id', $base)->assertJsonPath('publication_state', 'draft')->json('id');
        (new IndexDocument($revision))->handle(app(AiService::class));
        $this->assertNull(Document::findOrFail($original)->superseded_at);
        $this->putJson('/api/documents/'.$revision.'/metadata', [
            'folder' => 'Staff', 'tags' => ['leave'], 'expires_on' => now()->subDay()->toDateString(),
        ])->assertOk()->assertJsonPath('folder', 'Staff');
        $this->postJson('/api/documents/'.$revision.'/publish')->assertConflict();
        $this->putJson('/api/documents/'.$revision.'/metadata', ['expires_on' => now()->addDay()->toDateString()])->assertOk();
        $this->postJson('/api/documents/'.$revision.'/publish')->assertOk();
        $this->assertNotNull(Document::findOrFail($original)->superseded_at);
        $this->getJson('/api/documents/'.$revision.'/publication-history')->assertJsonPath('data.0.event', 'published');
        $this->travel(2)->days();
        $this->postJson('/api/chat', ['question' => 'Leave?', 'document_ids' => [$revision]])->assertUnprocessable();
    }

    public function test_knowledge_bases_are_scoped_and_organization_members_cannot_see_drafts(): void
    {
        Queue::fake();
        Storage::fake('local');
        $owner = User::factory()->create();
        $member = User::factory()->create();
        Sanctum::actingAs($owner);
        $organization = $this->postJson('/api/organizations', ['name' => 'Reviewed workspace'])->assertCreated()->json('id');
        $headers = ['X-Organization-Id' => $organization];
        $this->postJson('/api/organizations/'.$organization.'/members', ['user_id' => $member->id, 'role' => 'member'])->assertNoContent();
        $base = $this->postJson('/api/knowledge-bases', ['name' => 'Drafts', 'requires_approval' => true], $headers)
            ->assertCreated()->json('id');
        $upload = fn () => ['file' => UploadedFile::fake()->createWithContent('policy.txt', 'Synthetic draft.'), 'knowledge_base_id' => $base];
        $this->postJson('/api/documents', $upload())->assertNotFound();
        $id = $this->postJson('/api/documents', $upload(), $headers)->assertAccepted()->json('id');
        Sanctum::actingAs($member);
        $this->getJson('/api/knowledge-bases', $headers)->assertJsonPath('data.0.id', $base);
        $this->getJson('/api/knowledge-bases')->assertJsonCount(0, 'data');
        $this->getJson('/api/documents?knowledge_base_id='.$base, $headers)->assertJsonCount(0, 'data');
        $this->getJson('/api/documents/'.$id, $headers)->assertNotFound();
        $this->postJson('/api/documents/'.$id.'/publish', [], $headers)->assertForbidden();
    }

    public function test_failed_revision_preserves_current_version_and_success_archives_it(): void
    {
        Queue::fake();
        Storage::fake('local');
        $owner = User::factory()->create();
        Sanctum::actingAs($owner);
        $original = $this->postJson('/api/documents', [
            'file' => UploadedFile::fake()->createWithContent('policy.txt', 'Leave is 20 days.'),
        ])->assertAccepted()->json('id');
        Http::fake(['*/documents' => Http::sequence()->push(['chunks' => 1])->push([], 503)->push(['chunks' => 1])->push(['chunks' => 1])]);
        (new IndexDocument($original))->handle(app(AiService::class));

        $revision = $this->postJson('/api/documents', [
            'file' => UploadedFile::fake()->createWithContent('policy.txt', 'Leave is 25 days.'), 'supersedes_id' => $original,
        ])->assertAccepted()->assertJsonPath('version_number', 2)->json('id');
        try {
            (new IndexDocument($revision))->handle(app(AiService::class));
            $this->fail('Expected the synthetic indexing failure.');
        } catch (RuntimeException $error) {
            $this->assertSame('Document indexing failed.', $error->getMessage());
        }
        $this->assertSame('failed', Document::findOrFail($revision)->status);
        $this->assertNull(Document::findOrFail($original)->superseded_at);
        $this->deleteJson('/api/documents/'.$original)->assertConflict();
        $this->postJson('/api/documents/'.$revision.'/retry')->assertAccepted();
        Queue::pushed(IndexDocument::class, fn (IndexDocument $job) => $job->documentId === $revision)->last()->handle(app(AiService::class));
        $this->assertNotNull(Document::findOrFail($original)->superseded_at);
        $this->assertNull(Document::findOrFail($revision)->superseded_at);
        $this->postJson('/api/chat', ['question' => 'Annual leave?', 'document_ids' => [$original]])->assertUnprocessable();
        $this->getJson('/api/documents/'.$original.'/versions')
            ->assertJsonPath('data.0.id', $revision)->assertJsonPath('data.1.id', $original);
        $this->postJson('/api/documents/'.$original.'/retry')->assertAccepted();
        Queue::pushed(IndexDocument::class, fn (IndexDocument $job) => $job->documentId === $original)->last()->handle(app(AiService::class));
        $this->assertNotNull(Document::findOrFail($original)->superseded_at);
        $this->assertNull(Document::findOrFail($revision)->superseded_at);
    }

    public function test_revision_inherits_restrictions_and_revoke_applies_to_the_whole_family(): void
    {
        Queue::fake();
        Storage::fake('local');
        $owner = User::factory()->create();
        $member = User::factory()->create();
        Sanctum::actingAs($owner);
        $organization = $this->postJson('/api/organizations', ['name' => 'Revision access'])->assertCreated()->json('id');
        $headers = ['X-Organization-Id' => $organization];
        $this->postJson('/api/organizations/'.$organization.'/members', ['user_id' => $member->id, 'role' => 'member'])
            ->assertNoContent();
        $root = Document::create([
            'user_id' => $owner->id, 'organization_id' => $organization, 'name' => 'policy.txt', 'path' => 'test', 'status' => 'ready',
        ]);
        Storage::disk('local')->put($root->path, 'Original synthetic policy.');
        $this->putJson('/api/documents/'.$root->id.'/access', ['restricted' => true, 'user_ids' => [$member->id]], $headers)
            ->assertNoContent();
        $this->postJson('/api/documents', [
            'file' => UploadedFile::fake()->createWithContent('policy.txt', 'Original synthetic policy.'), 'supersedes_id' => $root->id,
        ], $headers)->assertConflict();
        $revision = $this->postJson('/api/documents', [
            'file' => UploadedFile::fake()->createWithContent('policy.txt', 'Revised synthetic policy.'), 'supersedes_id' => $root->id,
        ], $headers)->assertAccepted()->assertJsonPath('restricted', true)->json('id');
        Sanctum::actingAs($member);
        $this->getJson('/api/documents/'.$root->id.'/versions', $headers)->assertJsonCount(2, 'data');
        Sanctum::actingAs($owner);
        $this->putJson('/api/documents/'.$root->id.'/access', ['restricted' => true, 'user_ids' => []], $headers)
            ->assertNoContent();
        Sanctum::actingAs($member);
        $this->getJson('/api/documents/'.$root->id, $headers)->assertNotFound();
        $this->getJson('/api/documents/'.$revision, $headers)->assertNotFound();
    }

    public function test_comparison_requires_all_documents_to_be_accessible_and_rechecks_inflight_access(): void
    {
        $owner = User::factory()->create();
        Sanctum::actingAs($owner);
        $left = Document::create(['user_id' => $owner->id, 'name' => 'left.txt', 'path' => 'left', 'status' => 'ready']);
        $right = Document::create(['user_id' => $owner->id, 'name' => 'right.txt', 'path' => 'right', 'status' => 'ready']);
        $private = Document::create(['user_id' => User::factory()->create()->id, 'name' => 'private.txt', 'path' => 'private', 'status' => 'ready']);
        Http::fake(['*/compare' => function () use ($left, $right) {
            $right->update(['status' => 'deleting']);

            return Http::response([
                'baseline_id' => (string) $left->id, 'comparisons' => [[
                    'document_id' => (string) $right->id, 'counts' => ['added' => 0, 'removed' => 0, 'modified' => 0],
                    'changes' => [], 'omitted_changes' => 0,
                ]],
            ]);
        }]);
        $this->postJson('/api/document-comparisons', ['document_ids' => [$left->id, $private->id]])->assertUnprocessable();
        Http::assertNothingSent();
        $this->postJson('/api/document-comparisons', ['document_ids' => [$left->id, $right->id]])->assertConflict();
    }

    public function test_comparison_validates_report_scope_and_preserves_requested_order(): void
    {
        $owner = User::factory()->create();
        Sanctum::actingAs($owner);
        $left = Document::create(['user_id' => $owner->id, 'name' => 'left.txt', 'path' => 'left', 'status' => 'ready']);
        $right = Document::create(['user_id' => $owner->id, 'name' => 'right.txt', 'path' => 'right', 'status' => 'ready']);
        $report = [
            'baseline_id' => (string) $right->id, 'comparisons' => [[
                'document_id' => (string) $left->id, 'counts' => ['added' => 0, 'removed' => 0, 'modified' => 1],
                'changes' => [[
                    'kind' => 'modified', 'before_count' => 1, 'after_count' => 1,
                    'before' => [['location' => 'row 2', 'position' => 1, 'text' => 'Limit 20 euros.', 'truncated' => false]],
                    'after' => [['location' => 'row 2', 'position' => 1, 'text' => 'Limit 35 euros.', 'truncated' => false]],
                    'numeric_change' => ['before' => '20', 'after' => '35', 'delta' => '15'],
                ]],
                'omitted_changes' => 0,
            ]],
        ];
        $unexpected = $report;
        $unexpected['comparisons'][0]['document_id'] = (string) ($right->id + 100);
        Http::fake(['*/compare' => Http::sequence()->push($report)->push($unexpected)]);
        $body = ['document_ids' => [$right->id, $left->id]];
        $this->postJson('/api/document-comparisons', $body)->assertOk()
            ->assertJsonPath('documents.0.name', 'right.txt')
            ->assertJsonPath('comparisons.0.changes.0.numeric_change.delta', '15');
        $this->postJson('/api/document-comparisons', $body)->assertStatus(502);
    }

    public function test_comparison_hides_restricted_documents_and_blocks_revoked_grants(): void
    {
        $owner = User::factory()->create();
        $member = User::factory()->create();
        Sanctum::actingAs($owner);
        $organization = $this->postJson('/api/organizations', ['name' => 'Comparison access'])->assertCreated()->json('id');
        $headers = ['X-Organization-Id' => $organization];
        $this->postJson('/api/organizations/'.$organization.'/members', ['user_id' => $member->id, 'role' => 'member'])
            ->assertNoContent();
        $left = Document::create([
            'user_id' => $owner->id, 'organization_id' => $organization, 'name' => 'left.txt', 'path' => 'left', 'status' => 'ready',
        ]);
        $right = Document::create([
            'user_id' => $owner->id, 'organization_id' => $organization, 'name' => 'right.txt', 'path' => 'right', 'status' => 'ready', 'restricted' => true,
        ]);
        $body = ['document_ids' => [$left->id, $right->id]];
        Sanctum::actingAs($member);
        Http::preventStrayRequests();
        $this->postJson('/api/document-comparisons', $body, $headers)->assertUnprocessable();
        Http::assertNothingSent();
        DB::table('document_access_grants')->insert(['document_id' => $right->id, 'user_id' => $member->id]);
        Http::fake(['*/compare' => function () use ($left, $right, $member) {
            DB::table('document_access_grants')->where(['document_id' => $right->id, 'user_id' => $member->id])->delete();

            return Http::response([
                'baseline_id' => (string) $left->id, 'comparisons' => [[
                    'document_id' => (string) $right->id, 'counts' => ['added' => 0, 'removed' => 0, 'modified' => 0],
                    'changes' => [], 'omitted_changes' => 0,
                ]],
            ]);
        }]);
        $this->postJson('/api/document-comparisons', $body, $headers)->assertConflict();
    }

    public function test_preview_requires_current_document_access_before_and_after_the_index_read(): void
    {
        $owner = User::factory()->create();
        $member = User::factory()->create();
        Sanctum::actingAs($owner);
        $organization = $this->postJson('/api/organizations', ['name' => 'Preview access'])->assertCreated()->json('id');
        $headers = ['X-Organization-Id' => $organization];
        $this->postJson('/api/organizations/'.$organization.'/members', ['user_id' => $member->id, 'role' => 'member'])
            ->assertNoContent();
        $document = Document::create([
            'user_id' => $owner->id, 'organization_id' => $organization, 'name' => 'policy.txt',
            'path' => 'private-path', 'status' => 'ready', 'restricted' => true,
        ]);
        $route = '/api/documents/'.$document->id.'/preview';
        Sanctum::actingAs($member);
        Http::preventStrayRequests();
        $this->postJson($route, [], $headers)->assertNotFound();
        $this->postJson($route, ['offset' => -1], $headers)->assertUnprocessable();
        Http::assertNothingSent();

        $grant = ['document_id' => $document->id, 'user_id' => $member->id];
        DB::table('document_access_grants')->insert($grant);
        $response = [
            'offset' => 0, 'has_more' => false, 'matched_position' => 0,
            'passages' => [['position' => 0, 'location' => 'Page 1', 'text' => 'Annual leave is 25 days.']],
        ];
        $revoke = false;
        Http::fake(['*/preview' => function () use ($grant, $response, &$revoke) {
            if ($revoke) {
                DB::table('document_access_grants')->where($grant)->delete();
            }

            return Http::response($response);
        }]);
        $this->postJson($route, ['location' => 'Page 1', 'excerpt' => '25 days'], $headers)
            ->assertOk()->assertJsonPath('document.name', 'policy.txt')->assertJsonMissingPath('document.path')
            ->assertJsonPath('passages.0.text', 'Annual leave is 25 days.');
        Http::assertSent(fn ($request) => $request['owner_id'] === 'org-'.$organization && $request['document_id'] === (string) $document->id);
        $revoke = true;
        $this->postJson($route, [], $headers)->assertNotFound()->assertJsonMissingPath('passages');
    }

    public function test_workspace_review_requires_current_permissions_and_serializes_decisions(): void
    {
        $owner = User::factory()->create();
        $first = User::factory()->create();
        $second = User::factory()->create();
        $outsider = User::factory()->create();
        Sanctum::actingAs($owner);
        $org = $this->postJson('/api/organizations', ['name' => 'Review organization'])->assertCreated()->json('id');
        $headers = ['X-Organization-Id' => $org];
        $this->disableOtherWorkspaceActivity($org, [$owner, $first, $second]);
        foreach ([$first, $second] as $member) {
            $this->postJson('/api/organizations/'.$org.'/members', ['user_id' => $member->id, 'role' => 'member'])->assertNoContent();
        }
        $doc = Document::create(['user_id' => $owner->id, 'organization_id' => $org, 'name' => 'Private review subject',
            'path' => 'synthetic', 'status' => 'ready', 'restricted' => true]);
        $source = ['type' => 'document', 'subject_id' => $doc->id];
        $this->postJson('/api/reviews', $source + ['reviewer_ids' => [$outsider->id]], $headers)->assertUnprocessable();
        $this->postJson('/api/reviews', $source + ['reviewer_ids' => [$first->id]], $headers)->assertUnprocessable();
        $access = '/api/documents/'.$doc->id.'/access';
        $this->putJson($access, ['restricted' => true, 'user_ids' => [$first->id, $second->id]], $headers)->assertNoContent();
        $review = $this->postJson('/api/reviews', $source + ['reviewer_ids' => [$first->id, $second->id],
            'deadline' => now()->addHour()->toIso8601String()], $headers)->assertCreated()->assertJsonPath('state', 'pending')->json();
        $route = '/api/reviews/'.$review['id'];
        $this->postJson($route.'/decisions', ['revision' => 1, 'action' => 'completed'], $headers)->assertConflict();
        Sanctum::actingAs($first);
        $inbox = '/api/review-notifications';
        $notification = $this->getJson($inbox, $headers)->assertOk()->assertJsonPath('unread', 1)
            ->assertJsonCount(1, 'data')->assertJsonPath('data.0.action', 'assigned')
            ->assertDontSee('Private review subject')->json('data.0.id');
        $this->patchJson($inbox.'/read', ['id' => $notification], $headers)->assertOk();
        $this->patchJson($inbox.'/read', ['id' => $notification], $headers)->assertOk();
        $this->getJson($inbox, $headers)->assertOk()->assertJsonPath('unread', 0);
        $this->putJson($inbox.'/preferences', ['enabled' => false], $headers)->assertOk()->assertJsonPath('enabled', false);
        $this->getJson('/api/reviews?scope=assigned', $headers)->assertOk()->assertJsonCount(1, 'data');
        $this->putJson($route.'/assignments', ['revision' => 1, 'reviewer_ids' => [$second->id]], $headers)->assertForbidden();
        $this->postJson($route.'/decisions', ['revision' => 1, 'action' => 'changes_requested'], $headers)->assertUnprocessable();
        $this->postJson($route.'/decisions', ['revision' => 1, 'action' => 'in_progress'], $headers)
            ->assertOk()->assertJsonPath('state', 'in_progress');
        $this->postJson($route.'/decisions', ['revision' => 2, 'action' => 'approved', 'explanation' => 'Checked source'], $headers)
            ->assertOk()->assertJsonPath('state', 'in_progress');
        Sanctum::actingAs($second);
        $this->postJson($route.'/decisions', ['revision' => 2, 'action' => 'rejected', 'explanation' => 'Stale write'], $headers)->assertConflict();
        $this->postJson($route.'/decisions', ['revision' => 3, 'action' => 'changes_requested', 'explanation' => 'Revise section one'], $headers)
            ->assertOk()->assertJsonPath('state', 'changes_requested');
        Sanctum::actingAs($owner);
        $this->putJson($route.'/assignments', ['revision' => 4, 'reviewer_ids' => [$first->id], 'deadline' => now()->addHours(2)->toIso8601String()], $headers)
            ->assertOk()->assertJsonPath('state', 'approved');
        Sanctum::actingAs($second);
        $this->getJson($route, $headers)->assertNotFound();
        $this->getJson($inbox, $headers)->assertOk()->assertJsonCount(0, 'data')->assertJsonPath('unread', 0);
        $this->patchJson($inbox.'/read', ['id' => $notification], $headers)->assertNotFound();
        Sanctum::actingAs($owner);
        $this->postJson($route.'/decisions', ['revision' => 5, 'action' => 'completed'], $headers)
            ->assertOk()->assertJsonPath('state', 'completed');
        $this->postJson($route.'/decisions', ['revision' => 6, 'action' => 'canceled'], $headers)->assertConflict();
        $this->assertDatabaseHas('workspace_review_events', ['workspace_review_id' => $review['id'], 'action' => 'deadline_changed']);
        $this->getJson($inbox, $headers)->assertOk()->assertJsonPath('unread', 3)->assertDontSee('Revise section one');
        $this->patchJson($inbox.'/read', ['all' => true], $headers)->assertOk();
        $this->getJson($inbox, $headers)->assertOk()->assertJsonPath('unread', 0);
        $this->putJson($access, ['restricted' => true, 'user_ids' => []], $headers)->assertNoContent();
        Sanctum::actingAs($first);
        $this->getJson($route, $headers)->assertNotFound()->assertDontSee('Checked source');
        $this->getJson($inbox, $headers)->assertOk()->assertJsonCount(0, 'data')->assertJsonPath('unread', 0);
        $this->patchJson($inbox.'/read', ['id' => $notification], $headers)->assertNotFound();
        $this->getJson('/api/reviews?scope=assigned', $headers)->assertOk()->assertJsonCount(0, 'data');
        Sanctum::actingAs($outsider);
        $this->getJson($route, $headers)->assertNotFound();
        Sanctum::actingAs($owner);
        $doc->delete();
        $this->getJson($route, $headers)->assertNotFound();
        $this->assertDatabaseCount('workspace_review_events', 0);
        $this->assertDatabaseCount('review_notifications', 0);
    }

    public function test_workspace_review_of_conversation_requires_current_share_and_hides_obsolete_reviews(): void
    {
        $owner = User::factory()->create();
        $member = User::factory()->create();
        Sanctum::actingAs($owner);
        $org = $this->postJson('/api/organizations', ['name' => 'Conversation reviews'])->assertCreated()->json('id');
        $headers = ['X-Organization-Id' => $org];
        $this->disableOtherWorkspaceActivity($org, [$owner, $member]);
        $this->postJson('/api/organizations/'.$org.'/members', ['user_id' => $member->id, 'role' => 'member'])->assertNoContent();
        $thread = Conversation::create(['user_id' => $owner->id, 'organization_id' => $org, 'title' => 'Fixture', 'tracks_access' => true]);
        $thread->messages()->create(['role' => 'user', 'content' => 'Synthetic question']);
        $share = '/api/conversations/'.$thread->id.'/shares/'.$member->id;
        $data = ['type' => 'conversation', 'subject_id' => $thread->id, 'reviewer_ids' => [$member->id]];
        $this->postJson('/api/reviews', $data, $headers)->assertUnprocessable();
        $this->putJson($share, [], $headers)->assertNoContent();
        $review = $this->postJson('/api/reviews', $data + ['deadline' => now()->addHour()->toIso8601String()], $headers)
            ->assertCreated()->json('id');
        $route = '/api/reviews/'.$review;
        $this->travel(2)->hours();
        $this->artisan('review-notifications:overdue')->assertExitCode(0);
        $this->artisan('review-notifications:overdue')->assertExitCode(0);
        $this->assertSame(1, DB::table('workspace_review_events')->where('workspace_review_id', $review)->where('action', 'overdue')->count());
        Sanctum::actingAs($member);
        $this->getJson('/api/review-notifications', $headers)->assertOk()->assertJsonPath('unread', 2)
            ->assertJsonPath('data.0.action', 'overdue');
        $this->getJson($route, $headers)->assertOk()->assertJsonPath('overdue', true);
        $this->postJson($route.'/decisions', ['revision' => 1, 'action' => 'canceled'], $headers)->assertForbidden();
        Sanctum::actingAs($owner);
        $this->postJson($route.'/decisions', ['revision' => 1, 'action' => 'canceled'], $headers)->assertOk()->assertJsonPath('state', 'canceled');
        $next = $this->postJson('/api/reviews', $data, $headers)->assertCreated()->json('id');
        $thread->messages()->create(['role' => 'user', 'content' => 'New private question']);
        Sanctum::actingAs($member);
        $this->getJson('/api/reviews/'.$next, $headers)->assertNotFound();
        $this->getJson('/api/reviews?scope=assigned', $headers)->assertOk()->assertJsonCount(0, 'data');
        $this->travel(91)->days();
        $this->getJson('/api/review-notifications', $headers)->assertOk()->assertJsonCount(0, 'data');
        $this->artisan('review-notifications:prune')->assertExitCode(0);
        $this->assertDatabaseHas('review_notifications', ['user_id' => $member->id]);
        $this->artisan('review-notifications:prune', ['--apply' => true])->assertExitCode(0);
        $this->assertDatabaseCount('review_notifications', 0);
        $this->assertDatabaseHas('workspace_review_events', ['workspace_review_id' => $review, 'action' => 'overdue']);
    }

    public function test_shared_conversation_search_discussions_and_mentions_follow_current_access(): void
    {
        $owner = User::factory()->create(['name' => 'Atlas owner']);
        $member = User::factory()->create(['name' => 'Atlas recipient']);
        $excluded = User::factory()->create(['name' => 'Atlas excluded']);
        Sanctum::actingAs($owner);
        $org = $this->postJson('/api/organizations', ['name' => 'Atlas'])->assertCreated()->json('id');
        $headers = ['X-Organization-Id' => $org];
        $this->disableOtherWorkspaceActivity($org, [$owner, $member, $excluded]);
        foreach ([$member, $excluded] as $account) {
            $this->postJson('/api/organizations/'.$org.'/members', ['user_id' => $account->id, 'role' => 'member'])->assertNoContent();
        }
        $doc = Document::create(['user_id' => $owner->id, 'organization_id' => $org, 'name' => 'Policy', 'path' => 'fixture', 'status' => 'ready', 'restricted' => true]);
        $thread = Conversation::create(['user_id' => $owner->id, 'organization_id' => $org, 'title' => 'Atlas policy', 'tracks_access' => true]);
        $thread->messages()->create(['role' => 'assistant', 'content' => 'Fixture', 'sources' => [['document_id' => (string) $doc->id]]]);
        DB::table('conversation_documents')->insert(['conversation_id' => $thread->id, 'document_id' => $doc->id]);
        $grant = ['document_id' => $doc->id, 'user_id' => $member->id];
        DB::table('document_access_grants')->insert($grant);
        $route = '/api/conversations/'.$thread->id;
        $discussion = $route.'/comments';
        $this->putJson($route.'/shares/'.$member->id, [], $headers)->assertNoContent();
        $this->getJson($discussion.'/mentions?q=Atlas', $headers)->assertOk()
            ->assertJsonCount(1)->assertJsonPath('0.id', $member->id);
        $this->postJson($discussion, ['body' => 'Invisible', 'mentions' => [$excluded->id]], $headers)->assertUnprocessable();
        $this->assertDatabaseCount('conversation_comments', 0);
        $this->assertDatabaseCount('review_notifications', 0);
        $root = $this->postJson($discussion, ['body' => 'Check the wording', 'mentions' => [$member->id]], $headers)
            ->assertCreated()->json('id');
        $this->assertDatabaseHas('discussion_mention_events', ['conversation_comment_id' => $root, 'recipient_id' => $member->id]);
        Sanctum::actingAs($member);
        $inbox = '/api/review-notifications';
        $item = $this->getJson($inbox, $headers)->assertOk()->assertJsonPath('unread', 1)
            ->assertJsonPath('data.0.action', 'mention')->assertJsonPath('data.0.conversation_id', $thread->id)
            ->assertDontSee('Check the wording')->assertDontSee('Atlas policy')->json('data.0.id');
        $this->putJson($inbox.'/preferences', ['mentions_enabled' => false], $headers)->assertOk()
            ->assertJsonPath('mentions_enabled', false);
        Sanctum::actingAs($owner);
        $optedOut = $this->postJson($discussion, ['body' => 'Second mention', 'mentions' => [$member->id]], $headers)
            ->assertCreated()->json('id');
        $this->assertDatabaseCount('review_notifications', 1);
        $this->deleteJson($discussion.'/'.$optedOut, [], $headers)->assertNoContent();
        Sanctum::actingAs($excluded);
        $this->getJson($inbox, $headers)->assertOk()->assertJsonPath('unread', 0)->assertJsonCount(0, 'data');
        $this->patchJson($inbox.'/read', ['id' => $item], $headers)->assertNotFound();
        Sanctum::actingAs($member);
        $this->postJson('/api/search', ['query' => 'Atlas policy'], $headers)->assertOk()->assertJsonPath('shared_conversations.0.title', 'Atlas policy')
            ->assertJsonPath('shared_conversations.0.unresolved_discussions', 1)->assertDontSee('Check the wording');
        $this->getJson($discussion, $headers)->assertOk()->assertJsonPath('comments.data.0.mentions.0', 'Atlas recipient')
            ->assertJsonPath('unresolved', 1);
        $this->postJson($discussion, ['body' => 'Reviewed', 'parent_id' => $root], $headers)->assertCreated();
        $this->patchJson($discussion.'/'.$root, ['resolved' => true], $headers)->assertForbidden();
        $thread->messages()->create(['role' => 'user', 'content' => 'Later private turn']);
        $this->getJson($discussion, $headers)->assertNotFound();
        $this->getJson($inbox, $headers)->assertOk()->assertJsonPath('unread', 0)->assertJsonCount(0, 'data');
        $this->patchJson($inbox.'/read', ['id' => $item], $headers)->assertNotFound();
        $this->postJson('/api/search', ['query' => 'Atlas policy'], $headers)->assertOk()
            ->assertJsonPath('shared_conversations.0.unresolved_discussions', null);
        $this->getJson('/api/shared-conversations/'.$thread->id, $headers)->assertOk()->assertJsonCount(1, 'messages');
        DB::table('document_access_grants')->where($grant)->delete();
        $this->postJson('/api/search', ['query' => 'Atlas policy'], $headers)->assertOk()->assertJsonCount(0, 'shared_conversations');
        $this->getJson($discussion.'/mentions?q=Atlas', $headers)->assertNotFound();
        $this->getJson($discussion.'/history', $headers)->assertNotFound();
        Sanctum::actingAs($owner);
        $this->patchJson($discussion.'/'.$root, ['resolved' => true], $headers)->assertNoContent();
        $this->deleteJson($discussion.'/'.$root, [], $headers)->assertNoContent();
        $this->assertDatabaseCount('discussion_mention_events', 0);
        $this->assertDatabaseCount('review_notifications', 0);
        $this->getJson($discussion.'/history', $headers)->assertOk()->assertJsonPath('data.0.action', 'removed')
            ->assertDontSee('Check the wording');
    }

    public function test_document_discussion_scopes_threads_and_edits_to_current_authorized_members(): void
    {
        $owner = User::factory()->create();
        $member = User::factory()->create();
        Sanctum::actingAs($owner);
        $org = $this->postJson('/api/organizations', ['name' => 'Discussion test'])->assertCreated()->json('id');
        $headers = ['X-Organization-Id' => $org];
        $this->disableOtherWorkspaceActivity($org, [$owner, $member]);
        $this->postJson('/api/organizations/'.$org.'/members', ['user_id' => $member->id, 'role' => 'member'])->assertNoContent();
        $data = ['user_id' => $owner->id, 'organization_id' => $org, 'name' => 'sample.txt', 'path' => 'sample', 'status' => 'ready'];
        $document = Document::create($data + ['restricted' => true]);
        $other = Document::create($data);
        $path = '/api/documents/'.$document->id.'/comments';
        $root = $this->postJson($path, ['body' => 'Review this document'], $headers)->assertCreated()->json('id');
        Sanctum::actingAs($member);
        $this->getJson($path, $headers)->assertNotFound();
        $this->postJson($path, ['body' => 'Blocked reply', 'parent_id' => $root], $headers)->assertNotFound();
        $grant = ['document_id' => $document->id, 'user_id' => $member->id];
        DB::table('document_access_grants')->insert($grant);
        $this->postJson('/api/documents/'.$other->id.'/comments', ['body' => 'Wrong document', 'parent_id' => $root], $headers)
            ->assertNotFound();
        $reply = $this->postJson($path, ['body' => 'Member reply', 'parent_id' => $root], $headers)->assertCreated()->json('id');
        $this->patchJson($path.'/'.$root, ['body' => 'Other author'], $headers)->assertForbidden();
        $this->patchJson($path.'/'.$reply, ['body' => 'Updated reply'], $headers)->assertNoContent();
        $this->getJson($path.'?parent_id='.$root, $headers)->assertOk()
            ->assertJsonPath('comments.data.0.body', 'Updated reply')->assertJsonPath('comments.data.0.mine', true);
        Sanctum::actingAs($owner);
        $this->postJson($path, ['body' => 'Follow-up for member', 'parent_id' => $root, 'mentions' => [$member->id]], $headers)
            ->assertCreated();
        $this->patchJson($path.'/'.$root, ['resolved' => true], $headers)->assertNoContent();
        $this->getJson($path, $headers)->assertOk()->assertJsonPath('unresolved', 0);
        Sanctum::actingAs($member);
        $this->getJson('/api/review-notifications', $headers)->assertOk()->assertJsonPath('unread', 1)
            ->assertJsonPath('data.0.document_id', $document->id)->assertDontSee('Follow-up for member');
        $this->postJson($path, ['body' => 'Closed thread', 'parent_id' => $root], $headers)->assertConflict();
        $this->deleteJson($path.'/'.$reply, [], $headers)->assertNoContent();
        $this->getJson($path.'?parent_id='.$root, $headers)->assertOk()->assertJsonPath('comments.data.0.body', null);
        DB::table('document_access_grants')->where($grant)->delete();
        $this->getJson('/api/review-notifications', $headers)->assertOk()->assertJsonPath('unread', 0)->assertJsonCount(0, 'data');
        $this->getJson($path.'?parent_id='.$root, $headers)->assertNotFound()->assertDontSee('Updated reply');
    }

    public function test_conversation_share_is_read_only_scoped_and_revoked_when_sources_or_membership_change(): void
    {
        $owner = User::factory()->create();
        $member = User::factory()->create();
        $outside = User::factory()->create();
        Sanctum::actingAs($owner);
        $organization = $this->postJson('/api/organizations', ['name' => 'Sharing test'])->assertCreated()->json('id');
        $headers = ['X-Organization-Id' => $organization];
        $members = '/api/organizations/'.$organization.'/members';
        $this->postJson($members, ['user_id' => $member->id, 'role' => 'member'])->assertNoContent();
        $doc = Document::create([
            'user_id' => $owner->id, 'organization_id' => $organization, 'name' => 'fixture.txt',
            'path' => 'fixture.txt', 'status' => 'ready', 'restricted' => true,
        ]);
        $thread = Conversation::create([
            'user_id' => $owner->id, 'organization_id' => $organization, 'title' => 'Fixture', 'tracks_access' => true,
        ]);
        DB::table('conversation_documents')->insert(['conversation_id' => $thread->id, 'document_id' => $doc->id]);
        $thread->messages()->create(['role' => 'user', 'content' => 'Shared question']);
        $owned = '/api/conversations/'.$thread->id;
        $grant = $owned.'/shares/'.$member->id;
        $shared = '/api/shared-conversations/'.$thread->id;
        $this->putJson($grant, [], $headers)->assertUnprocessable();
        $this->putJson($owned.'/shares/'.$outside->id, [], $headers)->assertNotFound();
        $documentGrant = ['document_id' => $doc->id, 'user_id' => $member->id];
        DB::table('document_access_grants')->insert($documentGrant);
        $this->putJson($grant, [], $headers)->assertNoContent();
        $thread->messages()->create(['role' => 'assistant', 'content' => 'Later private answer']);
        $thread->update(['title' => 'Later private title']);
        $this->putJson($grant, [], $headers)->assertNoContent();
        $this->assertDatabaseCount('conversation_shares', 1);
        $this->assertDatabaseCount('conversation_share_events', 1);
        $this->getJson('/api/outgoing-conversation-shares', $headers)->assertOk()->assertJsonPath('data.0.id', $thread->id);
        Sanctum::actingAs($member);
        $this->getJson('/api/outgoing-conversation-shares', $headers)->assertOk()->assertJsonCount(0, 'data');
        $this->getJson('/api/shared-conversations?q=Later', $headers)->assertOk()->assertJsonCount(0, 'data');
        $this->getJson('/api/shared-conversations', $headers)->assertOk()->assertJsonPath('data.0.title', 'Fixture');
        $this->getJson($shared, $headers)->assertOk()->assertJsonCount(1, 'messages')
            ->assertJsonPath('messages.0.content', 'Shared question')->assertJsonMissing(['content' => 'Later private answer']);
        $message = $thread->messages()->firstOrFail();
        $message->update(['sources' => [['document_id' => '999999', 'excerpt' => 'Untracked content']]]);
        $this->getJson($shared, $headers)->assertNotFound()->assertDontSee('Untracked content');
        $message->update(['sources' => null]);
        $this->getJson($shared)->assertNotFound();
        $this->patchJson($owned, ['title' => 'Unauthorized'], $headers)->assertNotFound();
        $this->getJson($owned.'/share-history', $headers)->assertNotFound();
        $this->deleteJson($owned, [], $headers)->assertNotFound();
        DB::table('document_access_grants')->where($documentGrant)->delete();
        $this->getJson($shared, $headers)->assertNotFound();
        $this->getJson('/api/shared-conversations', $headers)->assertOk()->assertJsonCount(0, 'data');
        DB::table('document_access_grants')->insert($documentGrant);
        Sanctum::actingAs($owner);
        $this->deleteJson($grant, [], $headers)->assertNoContent();
        $this->getJson($owned.'/share-history', $headers)->assertOk()->assertJsonPath('data.0.action', 'revoked');
        Sanctum::actingAs($member);
        $this->getJson($shared, $headers)->assertNotFound();
        Sanctum::actingAs($owner);
        $this->putJson($grant, [], $headers)->assertNoContent();
        $this->deleteJson($members.'/'.$member->id)->assertNoContent();
        $this->assertDatabaseCount('conversation_shares', 0);
        $this->assertDatabaseCount('conversation_share_events', 4);
        $this->postJson($members, ['user_id' => $member->id, 'role' => 'member'])->assertNoContent();
        DB::table('document_access_grants')->insert($documentGrant);
        $this->putJson($grant, [], $headers)->assertNoContent();
        $doc->delete();
        Sanctum::actingAs($member);
        $this->getJson($shared, $headers)->assertNotFound();
    }

    public function test_interface_locale_is_account_scoped_and_auth_errors_use_the_requested_language(): void
    {
        $account = User::factory()->create();
        $other = User::factory()->create();
        $this->postJson('/api/login', ['email' => $account->email, 'password' => 'incorrect'], ['X-Interface-Locale' => 'ar'])
            ->assertUnprocessable()->assertJsonPath('errors.email.0', 'البريد الإلكتروني أو كلمة المرور غير صحيحة.');
        $this->postJson('/api/login', [], ['X-Interface-Locale' => 'ar'])
            ->assertUnprocessable()->assertJsonPath('errors.email.0', 'حقل البريد الإلكتروني مطلوب.');
        $this->patchJson('/api/user/locale', ['locale' => 'ar'])->assertUnauthorized();
        Sanctum::actingAs($account);
        $this->patchJson('/api/user/locale', ['locale' => 'fr'])->assertUnprocessable();
        $this->patchJson('/api/user/locale', ['locale' => 'ar', 'user_id' => $other->id])->assertOk()->assertJsonPath('locale', 'ar');
        $this->getJson('/api/user')->assertOk()->assertJsonPath('locale', 'ar');
        $this->assertSame('en', $other->fresh()->locale);
    }

    public function test_spreadsheet_analysis_uses_only_current_authorized_private_files(): void
    {
        $user = User::factory()->create();
        Sanctum::actingAs($user);
        Storage::fake('local');
        Storage::disk('local')->put('sample.csv', "Revenue\n12\n");
        $document = Document::create(['user_id' => $user->id, 'name' => 'sample.csv', 'path' => 'sample.csv', 'status' => 'ready']);
        $other = Document::create(['user_id' => User::factory()->create()->id, 'name' => 'private.csv', 'path' => 'private.csv', 'status' => 'ready']);
        Http::fake(['*/spreadsheet-analysis' => Http::response([
            'sheet' => 'CSV', 'columns' => [['name' => 'Revenue']], 'rows' => [['row' => 2, 'cells' => ['12']]],
        ])]);
        $this->postJson('/api/documents/'.$other->id.'/spreadsheet-analysis')->assertNotFound();
        $this->postJson('/api/documents/'.$other->id.'/spreadsheet-analysis', ['question' => 'Total Revenue', 'export' => 'xlsx'])
            ->assertNotFound();
        Http::assertNothingSent();
        $this->postJson('/api/documents/'.$document->id.'/spreadsheet-analysis', ['question' => 'Total Revenue'])
            ->assertOk()->assertJsonPath('rows.0.cells.0', '12')->assertHeader('Cache-Control', 'no-store, private');
        Http::assertSentCount(1);
    }

    public function test_streamed_turn_is_saved_once_and_retry_reuses_its_answer(): void
    {
        $this->withToken(User::factory()->create()->createToken('stream test')->plainTextToken);
        $answer = ['type' => 'final', 'answer' => '5', 'model' => 'local-router', 'sources' => []];
        $heartbeats = str_repeat("{\"type\":\"heartbeat\"}\n", 80);
        Http::fake(['*/chat/stream' => Http::response($heartbeats.json_encode($answer)."\n", 200, [
            'Content-Type' => 'application/x-ndjson',
        ])]);
        $body = ['question' => '2 + 3', 'document_ids' => [], 'client_turn_id' => (string) Str::uuid()];
        $first = $this->postJson('/api/chat/stream', $body)->assertOk()->streamedContent();
        $second = $this->postJson('/api/chat/stream', $body)->assertOk()->streamedContent();
        $this->assertStringContainsString('"answer":"5"', $first);
        $this->assertSame(80, substr_count($first, '"type":"heartbeat"'));
        $this->assertStringContainsString('"answer":"5"', $second);
        $this->assertDatabaseCount('messages', 2);
        $this->assertDatabaseCount('workspace_usage_events', 1);
        Http::assertSentCount(1);
    }

    public function test_streamed_duplicate_in_flight_does_not_call_the_ai_service(): void
    {
        $user = User::factory()->create();
        $this->withToken($user->createToken('concurrent fixture')->plainTextToken);
        $payload = ['question' => 'Fixture', 'document_ids' => [], 'client_turn_id' => (string) Str::uuid()];
        $key = hash('sha256', json_encode([$user->id, (string) $user->id, $payload], JSON_THROW_ON_ERROR));
        $lock = Cache::lock('chat-turn:'.$key, 190);
        $this->assertTrue($lock->get());
        Http::fake();
        try {
            $body = $this->postJson('/api/chat/stream', $payload)->assertOk()->streamedContent();
            $this->assertStringContainsString('"status":409', $body);
            Http::assertNothingSent();
            $this->assertDatabaseCount('messages', 0);
        } finally {
            $lock->release();
        }
    }

    public function test_regenerating_completed_answer_uses_saved_scope_and_replays_without_billing_twice(): void
    {
        $user = User::factory()->create();
        $this->withToken($user->createToken('regeneration fixture')->plainTextToken);
        $document = Document::create([
            'user_id' => $user->id, 'name' => 'Policy.txt', 'path' => 'synthetic-policy', 'status' => 'ready', 'chunks' => 1,
        ]);
        Http::fake(['*/chat/stream' => function ($request) use ($document) {
            $model = $request['model'] ?? 'openai-fixture';
            $source = ['id' => 1, 'document_id' => (string) $document->id, 'location' => 'Paragraph 1',
                'excerpt' => $model === 'openai-fixture' ? 'Original evidence.' : 'Fresh evidence.'];

            return Http::response(json_encode(['type' => 'final', 'answer' => 'Grounded answer [1].',
                'sources' => [$source], 'model' => $model])."\n", 200, ['Content-Type' => 'application/x-ndjson']);
        }]);
        $original = $this->postJson('/api/chat/stream', [
            'question' => 'What does the policy say?', 'document_ids' => [$document->id], 'client_turn_id' => (string) Str::uuid(),
        ])->assertOk()->streamedContent();
        $answer = json_decode(last(explode("\n", trim($original))), true, flags: JSON_THROW_ON_ERROR)['answer'];
        $request = ['conversation_id' => $answer['conversation_id'], 'regenerate_message_id' => $answer['assistant_message_id'],
            'client_turn_id' => (string) Str::uuid(), 'model' => 'gemini/gemini-fixture'];

        $this->postJson('/api/chat/stream', [...$request, 'document_ids' => []])->assertUnprocessable();
        $this->postJson('/api/chat/stream', [...$request, 'question' => 'Different question'])->assertUnprocessable();
        Http::assertSentCount(1);

        $lock = Cache::lock('chat-regeneration:'.$answer['assistant_message_id'], 190);
        $this->assertTrue($lock->get());
        try {
            $this->assertStringContainsString('"status":409', $this->postJson('/api/chat/stream', $request)->assertOk()->streamedContent());
            Http::assertSentCount(1);
        } finally {
            $lock->release();
        }
        $first = $this->postJson('/api/chat/stream', $request)->assertOk()->streamedContent();
        $replay = $this->postJson('/api/chat/stream', $request)->assertOk()->streamedContent();
        $this->assertStringContainsString('Fresh evidence.', $first);
        $this->assertStringContainsString('Fresh evidence.', $replay);
        $this->assertStringNotContainsString('Original evidence.', $first);
        $this->assertStringContainsString('"status":409', $this->postJson('/api/chat/stream', [
            ...$request, 'client_turn_id' => (string) Str::uuid(),
        ])->assertOk()->streamedContent());
        $this->assertDatabaseCount('messages', 3);
        $this->assertDatabaseCount('workspace_usage_events', 2);
        Http::assertSentCount(2);
        Http::assertSent(fn ($outbound) => $outbound['model'] === 'gemini/gemini-fixture'
            && $outbound['document_ids'] === [(string) $document->id] && $outbound['question'] === 'What does the policy say?'
            && $outbound['history'] === []);

        $document->update(['status' => 'failed']);
        $this->postJson('/api/chat/stream', $request)->assertUnprocessable();
        Sanctum::actingAs(User::factory()->create());
        $this->postJson('/api/chat/stream', $request)->assertNotFound();
        Http::assertSentCount(2);
    }

    public function test_general_regeneration_excludes_the_answer_being_regenerated_and_preserves_follow_up_history(): void
    {
        $user = User::factory()->create();
        $this->withToken($user->createToken('general regeneration fixture')->plainTextToken);
        $thread = Conversation::create(['user_id' => $user->id, 'title' => 'Regeneration fixture']);
        foreach ([['user', 'Prior question'], ['assistant', 'Prior answer'], ['user', 'Current question'],
            ['assistant', 'Superseded answer']] as [$role, $content]) {
            $thread->messages()->create(['role' => $role, 'content' => $content, 'context_document_ids' => []]);
        }
        $target = $thread->messages()->reorder('id', 'desc')->firstOrFail();
        Http::fake([
            '*/chat/stream' => Http::response("{\"type\":\"final\",\"answer\":\"New answer\",\"sources\":[],\"model\":\"local-router\"}\n",
                200, ['Content-Type' => 'application/x-ndjson']),
            '*/chat' => Http::response(['answer' => 'Follow-up answer', 'sources' => [], 'model' => 'local-router']),
        ]);
        $stream = $this->postJson('/api/chat/stream', ['conversation_id' => $thread->id,
            'regenerate_message_id' => $target->id, 'client_turn_id' => (string) Str::uuid()])->assertOk()->streamedContent();
        $this->assertStringContainsString('New answer', $stream);
        Http::assertSent(fn ($outbound) => $outbound['question'] === 'Current question' && $outbound['history'] === [
            ['role' => 'user', 'content' => 'Prior question'],
            ['role' => 'assistant', 'content' => 'Prior answer'],
        ]);
        $this->postJson('/api/chat', ['conversation_id' => $thread->id, 'question' => 'Follow-up', 'document_ids' => []])->assertOk();
        Http::assertSent(fn ($outbound) => $outbound['question'] === 'Follow-up' && $outbound['history'] === [
            ['role' => 'user', 'content' => 'Current question'],
            ['role' => 'assistant', 'content' => 'New answer'],
        ]);
    }

    public function test_regeneration_discards_result_if_workspace_grant_is_revoked_during_generation(): void
    {
        $owner = User::factory()->create();
        $member = User::factory()->create();
        Sanctum::actingAs($owner);
        $organization = $this->postJson('/api/organizations', ['name' => 'Regeneration grant fixture'])->assertCreated()->json('id');
        $this->postJson('/api/organizations/'.$organization.'/members', ['user_id' => $member->id, 'role' => 'member'])
            ->assertNoContent();
        $document = Document::create(['user_id' => $owner->id, 'organization_id' => $organization,
            'name' => 'Restricted policy.txt', 'path' => 'synthetic-policy', 'status' => 'ready', 'restricted' => true]);
        $grant = ['document_id' => $document->id, 'user_id' => $member->id];
        DB::table('document_access_grants')->insert($grant);
        $thread = Conversation::create(['user_id' => $member->id, 'organization_id' => $organization,
            'title' => 'Scoped answer', 'tracks_access' => true]);
        DB::table('conversation_documents')->insert(['conversation_id' => $thread->id, 'document_id' => $document->id]);
        $thread->messages()->create(['role' => 'user', 'content' => 'What is the policy?', 'context_document_ids' => [$document->id]]);
        $answer = $thread->messages()->create(['role' => 'assistant', 'content' => 'Original answer', 'context_document_ids' => [$document->id]]);
        app('auth')->forgetGuards();
        $this->withToken($member->createToken('revoked regeneration fixture')->plainTextToken);
        Http::fake(['*/chat/stream' => function () use ($grant) {
            DB::table('document_access_grants')->where($grant)->delete();

            return Http::response("{\"type\":\"final\",\"answer\":\"Restricted result\",\"sources\":[],\"model\":\"local-excerpts\"}\n",
                200, ['Content-Type' => 'application/x-ndjson']);
        }]);
        $request = ['conversation_id' => $thread->id, 'regenerate_message_id' => $answer->id, 'client_turn_id' => (string) Str::uuid()];
        $scope = ['X-Organization-Id' => $organization];
        $stream = $this->postJson('/api/chat/stream', $request, $scope)->assertOk()->streamedContent();
        $this->assertStringContainsString('"status":404', $stream);
        $this->assertStringNotContainsString('Restricted result', $stream);
        $this->assertDatabaseCount('messages', 2);
        $this->postJson('/api/chat/stream', $request, $scope)->assertNotFound();
        Http::assertSentCount(1);
    }

    public function test_general_follow_up_only_uses_a_proven_general_turn_from_its_conversation(): void
    {
        $user = User::factory()->create();
        $this->withToken($user->createToken('general-history-fixture')->plainTextToken);
        Http::fake(['*/chat' => Http::response([
            'answer' => 'A synthetic answer', 'model' => 'openai-fixture', 'sources' => [],
        ])]);
        $turn = ['question' => 'Draft a synthetic introduction', 'document_ids' => []];
        $conversation = $this->postJson('/api/chat', $turn)->assertOk()->json('conversation_id');
        $thread = Conversation::findOrFail($conversation);
        $thread->messages()->create(['role' => 'user', 'content' => 'Unclassified historic prompt', 'context_document_ids' => []]);
        $thread->messages()->create(['role' => 'assistant', 'content' => 'Unclassified historic response']);
        $this->postJson('/api/chat', [
            'question' => 'Shorten it', 'document_ids' => [], 'conversation_id' => $conversation,
        ])->assertOk()->assertJsonPath('sources', []);

        Http::assertSent(fn ($request) => $request['question'] === 'Shorten it' && $request['history'] === [
            ['role' => 'user', 'content' => 'Draft a synthetic introduction'],
            ['role' => 'assistant', 'content' => 'A synthetic answer'],
        ]);
    }

    public function test_router_model_label_cannot_remove_a_turns_document_scope(): void
    {
        $owner = User::factory()->create();
        Sanctum::actingAs($owner);
        $org = $this->postJson('/api/organizations', ['name' => 'Model scope fixture'])->assertCreated()->json('id');
        $document = Document::create([
            'user_id' => $owner->id, 'organization_id' => $org, 'name' => 'policy.txt',
            'path' => 'synthetic-policy', 'status' => 'ready', 'chunks' => 1,
        ]);
        Http::fake(['*/chat' => Http::response(['answer' => '5', 'model' => 'local-router', 'sources' => []])]);
        $id = $this->postJson('/api/chat', ['question' => '2 + 3', 'document_ids' => [$document->id]],
            ['X-Organization-Id' => $org])->assertOk()->json('conversation_id');

        $this->assertDatabaseHas('conversation_documents', ['conversation_id' => $id, 'document_id' => $document->id]);
    }

    public function test_stream_switches_models_in_one_conversation_and_summarizes_each_provider(): void
    {
        $this->withToken(User::factory()->create()->createToken('model switching fixture')->plainTextToken);
        config(['ai.generation_rates' => [
            'openai-fixture' => ['input' => 1_000_000, 'output' => 2_000_000],
            'gemini/gemini-fixture' => ['input' => 3_000_000, 'output' => 4_000_000],
        ]]);
        Http::fake(['*/chat/stream' => function ($request) {
            $model = $request['model'];
            $event = ['type' => 'final', 'answer' => 'Fixture answer.', 'model' => $model.'-reported', 'configured_model' => $model, 'sources' => [],
                'usage' => ['prompt_tokens' => 5, 'completion_tokens' => 4, 'total_tokens' => 9]];

            return Http::response(json_encode($event)."\n", 200, ['Content-Type' => 'application/x-ndjson']);
        }]);

        $conversation = null;
        foreach (['openai-fixture', 'gemini/gemini-fixture'] as $model) {
            $stream = $this->postJson('/api/chat/stream', [
                'question' => 'Fixture question', 'model' => $model, 'document_ids' => [],
                'conversation_id' => $conversation, 'client_turn_id' => (string) Str::uuid(),
            ])->assertOk()->streamedContent();
            $answer = json_decode(last(explode("\n", trim($stream))), true, flags: JSON_THROW_ON_ERROR)['answer'];
            $this->assertSame($model.'-reported', $answer['model']);
            $this->assertArrayNotHasKey('configured_model', $answer);
            $this->assertSame($conversation ?? $answer['conversation_id'], $answer['conversation_id']);
            $conversation = $answer['conversation_id'];
        }

        $this->assertDatabaseCount('conversations', 1);
        $this->assertDatabaseCount('messages', 4);
        $this->getJson('/api/conversations/'.$conversation)->assertOk()->assertJsonPath('preferred_model', 'gemini/gemini-fixture');
        $this->getJson('/api/analytics')->assertOk()->assertJsonPath('providers', [
            ['provider' => 'gemini', 'requests' => 1, 'generation_tokens' => 9, 'estimated_generation_cost_microusd' => 31, 'cost_observations' => 1],
            ['provider' => 'openai', 'requests' => 1, 'generation_tokens' => 9, 'estimated_generation_cost_microusd' => 13, 'cost_observations' => 1],
        ]);
    }

    public function test_stream_only_forwards_allowlisted_provider_errors(): void
    {
        $this->withToken(User::factory()->create()->createToken('provider error fixture')->plainTextToken);
        Http::fake(['*/chat/stream' => Http::sequence()
            ->push("{\"type\":\"error\",\"status\":502,\"code\":\"provider_quota\",\"detail\":\"private upstream text\"}\n", 200, ['Content-Type' => 'application/x-ndjson'])
            ->push("{\"type\":\"error\",\"status\":502,\"code\":\"private upstream text\"}\n", 200, ['Content-Type' => 'application/x-ndjson'])]);
        foreach ([true, false] as $safe) {
            $stream = $this->postJson('/api/chat/stream', [
                'question' => 'Fixture question', 'document_ids' => [], 'client_turn_id' => (string) Str::uuid(),
            ])->assertOk()->streamedContent();
            $this->assertSame($safe, str_contains($stream, 'provider_quota'));
            $this->assertStringNotContainsString('private upstream text', $stream);
        }
        $this->assertDatabaseCount('messages', 0);
        Http::assertSentCount(2);
    }

    public function test_interrupted_stream_never_saves_provisional_messages(): void
    {
        $this->withToken(User::factory()->create()->createToken('stream test')->plainTextToken);
        Http::fake(['*/chat/stream' => Http::response("{\"type\":\"claim\",\"text\":\"Provisional text\"}\n", 200, [
            'Content-Type' => 'application/x-ndjson',
        ])]);
        $body = ['question' => '2 + 3', 'document_ids' => [], 'client_turn_id' => (string) Str::uuid()];
        $stream = $this->postJson('/api/chat/stream', $body)->assertOk()->streamedContent();
        $this->assertStringContainsString('"type":"claim"', $stream);
        $this->assertStringContainsString('"type":"error"', $stream);
        $this->assertDatabaseCount('messages', 0);
        $this->assertDatabaseHas('workspace_usage_events', ['outcome' => 'failed']);
    }

    public function test_stream_reports_upstream_timeout_without_leaking_response_details(): void
    {
        $this->withToken(User::factory()->create()->createToken('stream test')->plainTextToken);
        Http::fake(['*/chat/stream' => Http::response(['detail' => 'Synthetic upstream information'], 504)]);
        $body = ['question' => '2 + 3', 'document_ids' => [], 'client_turn_id' => (string) Str::uuid()];

        $stream = $this->postJson('/api/chat/stream', $body)->assertOk()->streamedContent();

        $this->assertStringContainsString('"status":504', $stream);
        $this->assertStringNotContainsString('Synthetic upstream information', $stream);
        $this->assertDatabaseCount('messages', 0);
    }

    public function test_stream_rejects_a_final_frame_without_a_newline_and_can_retry_the_same_turn(): void
    {
        $this->withToken(User::factory()->create()->createToken('stream test')->plainTextToken);
        $final = json_encode(['type' => 'final', 'answer' => 'Fixture answer.', 'model' => 'local-excerpts', 'sources' => []]);
        $headers = ['Content-Type' => 'application/x-ndjson'];
        Http::fake(['*/chat/stream' => Http::sequence()->push($final, 200, $headers)->push($final."\n", 200, $headers)]);
        $body = ['question' => 'Fixture question', 'document_ids' => [], 'client_turn_id' => (string) Str::uuid()];

        $first = $this->postJson('/api/chat/stream', $body)->assertOk()->streamedContent();
        $this->assertStringContainsString('"status":502', $first);
        $this->assertDatabaseCount('messages', 0);
        $retry = $this->postJson('/api/chat/stream', $body)->assertOk()->streamedContent();
        $this->assertStringContainsString('"type":"final"', $retry);
        $this->assertDatabaseCount('messages', 2);
    }

    public function test_stream_marks_only_a_selected_missing_index_failed_and_preserves_saved_upload(): void
    {
        $user = User::factory()->create();
        $this->withToken($user->createToken('stream test')->plainTextToken);
        Storage::fake('local');
        $missing = Document::create(['user_id' => $user->id, 'name' => 'missing.txt', 'path' => 'missing.txt',
            'status' => 'ready', 'chunks' => 1]);
        $present = Document::create(['user_id' => $user->id, 'name' => 'present.txt', 'path' => 'present.txt',
            'status' => 'ready', 'chunks' => 1]);
        Storage::disk('local')->put('missing.txt', 'Synthetic private document');
        $headers = ['Content-Type' => 'application/x-ndjson'];
        $event = ['type' => 'error', 'status' => 409, 'code' => 'document_index_missing'];
        Http::fake(['*/chat/stream' => Http::sequence()
            ->push(json_encode($event + ['document_ids' => [(string) $present->id]])."\n", 200, $headers)
            ->push(json_encode($event + ['document_ids' => [(string) $missing->id]])."\n", 200, $headers)]);
        $body = ['question' => 'Fixture question', 'document_ids' => [$missing->id], 'client_turn_id' => (string) Str::uuid()];

        $invalid = $this->postJson('/api/chat/stream', $body)->assertOk()->streamedContent();
        $this->assertStringContainsString('"status":502', $invalid);
        $this->assertSame('ready', $present->fresh()->status);
        $error = $this->postJson('/api/chat/stream', $body)->assertOk()->streamedContent();
        $this->assertStringContainsString('"code":"document_index_missing"', $error);
        $this->assertStringNotContainsString('"document_ids"', $error);
        $this->assertSame('failed', $missing->fresh()->status);
        Storage::disk('local')->assertExists('missing.txt');
        $this->assertDatabaseCount('messages', 0);
        Queue::fake();
        $this->postJson('/api/documents/'.$missing->id.'/retry')->assertAccepted()->assertJsonPath('status', 'pending');
    }

    public function test_revoked_token_stops_provisional_content_before_it_is_sent(): void
    {
        $user = User::factory()->create();
        $token = $user->createToken('stream test');
        $this->withToken($token->plainTextToken);
        Http::fake(['*/chat/stream' => function () use ($token) {
            $token->accessToken->delete();

            return Http::response("{\"type\":\"claim\",\"text\":\"Private provisional answer\"}\n", 200, [
                'Content-Type' => 'application/x-ndjson',
            ]);
        }]);
        $body = ['question' => '2 + 3', 'document_ids' => [], 'client_turn_id' => (string) Str::uuid()];
        $stream = $this->postJson('/api/chat/stream', $body)->assertOk()->streamedContent();
        $this->assertStringNotContainsString('Private provisional answer', $stream);
        $this->assertStringContainsString('"status":401', $stream);
        $this->assertDatabaseCount('messages', 0);
    }

    public function test_document_reindex_during_generation_blocks_stale_provisional_content(): void
    {
        $user = User::factory()->create();
        $this->withToken($user->createToken('stream test')->plainTextToken);
        $document = Document::create(['user_id' => $user->id, 'name' => 'policy.txt', 'path' => 'policy.txt',
            'status' => 'ready', 'chunks' => 1]);
        Http::fake(['*/chat/stream' => function () use ($document) {
            $document->update(['status' => 'pending', 'index_generation' => $document->index_generation + 1]);

            return Http::response("{\"type\":\"claim\",\"text\":\"Obsolete provisional answer\"}\n", 200, [
                'Content-Type' => 'application/x-ndjson',
            ]);
        }]);

        $stream = $this->postJson('/api/chat/stream', [
            'question' => 'Fixture question', 'document_ids' => [$document->id], 'client_turn_id' => (string) Str::uuid(),
        ])->assertOk()->streamedContent();

        $this->assertStringNotContainsString('Obsolete provisional answer', $stream);
        $this->assertStringContainsString('"status":409', $stream);
        $this->assertDatabaseCount('messages', 0);
    }

    public function test_passage_search_only_sends_filtered_authorized_documents_to_the_index(): void
    {
        $user = User::factory()->create();
        Sanctum::actingAs($user);
        $allowed = Document::create(['user_id' => $user->id, 'name' => 'policy.txt', 'path' => 'allowed', 'status' => 'ready']);
        Document::create(['user_id' => $user->id, 'name' => 'policy.pdf', 'path' => 'other-type', 'status' => 'ready']);
        Document::create(['user_id' => User::factory()->create()->id, 'name' => 'policy.txt', 'path' => 'other', 'status' => 'ready']);
        Http::fake(['*/search/passages' => Http::response([
            'has_more' => false,
            'passages' => [['document_id' => (string) $allowed->id, 'position' => 0, 'location' => 'document', 'text' => 'Annual leave is 20 days.']],
        ])]);
        $this->postJson('/api/search', ['mode' => 'keyword', 'file_type' => 'txt', 'query' => 'annual leave'])
            ->assertOk()->assertJsonPath('passages.0.name', 'policy.txt')->assertJsonMissingPath('passages.0.path');
        Http::assertSent(fn ($request) => $request['owner_id'] === (string) $user->id
            && $request['document_ids'] === [(string) $allowed->id]);
    }

    public function test_semantic_search_reports_the_workspace_provider_budget(): void
    {
        $user = User::factory()->create();
        Sanctum::actingAs($user);
        Document::create(['user_id' => $user->id, 'name' => 'policy.txt', 'path' => 'synthetic', 'status' => 'ready']);
        Http::fake(['*/search/passages' => Http::response([], 429, ['X-Provider-Error' => 'provider_budget_exceeded'])]);
        $this->postJson('/api/search', ['mode' => 'hybrid', 'query' => 'annual leave'])
            ->assertTooManyRequests()->assertJsonPath('message', 'The workspace reached its external AI budget.');
    }

    public function test_routed_chat_accepts_empty_document_selection_and_validated_metadata(): void
    {
        Sanctum::actingAs(User::factory()->create());
        Http::fake(['*/chat' => Http::response([
            'answer' => '5', 'model' => 'local-router', 'sources' => [],
            'routing' => ['intent' => 'numerical', 'reason' => 'explicit_expression', 'outcome' => 'answered', 'latency_ms' => 0.15],
        ])]);

        $this->postJson('/api/chat', ['question' => '2 + 3', 'document_ids' => []])
            ->assertOk()->assertJsonPath('answer', '5')->assertJsonPath('routing.intent', 'numerical');
        $this->assertDatabaseCount('messages', 2);
        Http::assertSent(fn ($request) => $request['document_ids'] === [] && $request['history'] === []);
    }

    public function test_follow_up_context_only_includes_bounded_questions_from_selected_documents(): void
    {
        $user = User::factory()->create();
        Sanctum::actingAs($user);
        $first = Document::create(['user_id' => $user->id, 'name' => 'first.txt', 'path' => 'first', 'status' => 'ready']);
        $second = Document::create(['user_id' => $user->id, 'name' => 'second.txt', 'path' => 'second', 'status' => 'ready']);
        $conversation = Conversation::create(['user_id' => $user->id, 'title' => 'Test conversation']);
        foreach (range(1, 6) as $turn) {
            $conversation->messages()->create(['role' => 'user', 'content' => "Test question $turn", 'context_document_ids' => [$first->id]]);
        }
        $conversation->messages()->create(['role' => 'user', 'content' => 'Different document', 'context_document_ids' => [$second->id]]);
        $conversation->messages()->create(['role' => 'user', 'content' => 'Legacy question']);
        $conversation->messages()->create(['role' => 'assistant', 'content' => 'Never reuse this answer as evidence.']);
        Http::fake(['*/chat' => Http::response(['answer' => 'Follow-up.', 'model' => 'test-model', 'sources' => []])]);

        $this->postJson('/api/chat', ['question' => 'What about that?', 'document_ids' => [$first->id], 'conversation_id' => $conversation->id])
            ->assertOk();
        Http::assertSent(fn ($request) => $request['history'] === ['Test question 4', 'Test question 5', 'Test question 6']);
    }

    public function test_search_and_deletion_preserve_conversation_ownership(): void
    {
        $owner = User::factory()->create();
        $other = User::factory()->create();
        $thread = Conversation::create(['user_id' => $owner->id, 'title' => 'Travel policy']);
        $thread->messages()->create(['role' => 'user', 'content' => 'Allow a 50% reimbursement.']);
        $otherThread = Conversation::create(['user_id' => $other->id, 'title' => 'Other travel policy']);
        $otherThread->messages()->create(['role' => 'user', 'content' => 'Allow a 50% reimbursement.']);

        Sanctum::actingAs($other);
        $this->deleteJson('/api/conversations/'.$thread->id)->assertNotFound();
        Sanctum::actingAs($owner);
        $this->getJson('/api/conversations?q=50%25')->assertJsonCount(1, 'data')->assertJsonPath('data.0.id', $thread->id);
        $this->getJson('/api/conversations?q=travel')->assertJsonCount(1, 'data');
        $this->getJson('/api/conversations?q=_')->assertJsonCount(0, 'data');
        $this->getJson('/api/conversations/'.$thread->id)
            ->assertJsonPath('recent_topics.0', 'Allow a 50% reimbursement.')
            ->assertJsonMissingPath('messages.0.context_document_ids');
        $this->deleteJson('/api/conversations/'.$thread->id)->assertNoContent();
        $this->assertModelMissing($thread);
        $this->assertDatabaseMissing('messages', ['conversation_id' => $thread->id]);
    }

    public function test_conversation_retention_preview_does_not_delete_and_apply_keeps_recent_threads(): void
    {
        config(['ai.conversation_retention_days' => 10]);
        $owner = User::factory()->create();
        $expired = Conversation::create(['user_id' => $owner->id, 'title' => 'Old', 'updated_at' => now()->subDays(20)]);
        $recent = Conversation::create(['user_id' => $owner->id, 'title' => 'Recent']);
        $expired->messages()->create(['role' => 'user', 'content' => 'Expired fixture.']);
        $this->artisan('conversations:prune')->assertSuccessful();
        $this->assertModelExists($expired);
        $this->artisan('conversations:prune', ['--apply' => true])->assertSuccessful();
        $this->assertModelMissing($expired);
        $this->assertDatabaseMissing('messages', ['conversation_id' => $expired->id]);
        $this->assertModelExists($recent);
    }

    public function test_registration_login_and_logout(): void
    {
        $registration = $this->postJson('/api/register', ['name' => 'Test', 'email' => 'test@example.com', 'password' => 'strong-password', 'password_confirmation' => 'strong-password']);
        $registration->assertCreated()->assertJsonStructure(['token', 'user']);
        $registration->assertHeader('Cache-Control', 'no-store, private')->assertHeaderMissing('Set-Cookie');
        $this->postJson('/api/login', ['email' => 'test@example.com', 'password' => 'wrong'])->assertUnprocessable();
        $login = $this->postJson('/api/login', ['email' => 'test@example.com', 'password' => 'strong-password'])->assertOk();
        $login->assertHeader('Cache-Control', 'no-store, private')->assertHeaderMissing('Set-Cookie');
        $this->withToken($login->json('token'))->postJson('/api/logout')->assertNoContent();
        $this->assertDatabaseCount('personal_access_tokens', 1);
    }

    public function test_time_expired_sessions_require_sign_in_again_in_both_locales(): void
    {
        $this->freezeTime();
        foreach (['en', 'ar'] as $locale) {
            $email = 'expiring-'.$locale.'@example.test';
            $password = Str::random(24);
            $credentials = ['email' => $email, 'password' => $password];
            $headers = ['X-Interface-Locale' => $locale];
            $registered = $this->postJson('/api/register', $credentials + [
                'name' => 'Synthetic expiry fixture', 'password_confirmation' => $password, 'locale' => $locale,
            ], $headers)->assertCreated();
            $tokenHeaders = $headers + ['Authorization' => 'Bearer '.$registered->json('token')];
            $this->travel(7)->days();
            $this->travel(-1)->seconds();
            app('auth')->forgetGuards();
            $profile = $this->getJson('/api/user', $tokenHeaders)->assertOk()->assertJsonPath('locale', $locale);
            $this->assertTrue($profile->headers->hasCacheControlDirective('no-store'));

            $this->travel(2)->seconds();
            app('auth')->forgetGuards();
            $this->getJson('/api/user', $tokenHeaders)->assertUnauthorized();
            $signedIn = $this->postJson('/api/login', $credentials, $headers)->assertOk()->assertJsonPath('user.locale', $locale);
            $this->assertNotSame($registered->json('token'), $signedIn->json('token'));
            app('auth')->forgetGuards();
            $this->getJson('/api/user', $headers + ['Authorization' => 'Bearer '.$signedIn->json('token')])
                ->assertOk()->assertJsonPath('locale', $locale);
        }
    }

    public function test_upload_requires_auth_and_queues_private_document(): void
    {
        Queue::fake();
        Storage::fake('local');
        $this->getJson('/api/documents')->assertUnauthorized();
        $this->get('/api/documents')->assertUnauthorized()->assertJsonPath('message', 'Unauthenticated.');
        $user = User::factory()->create();
        Sanctum::actingAs($user);
        $result = $this->postJson('/api/documents', ['file' => UploadedFile::fake()->createWithContent('policy.txt', 'Annual leave is 20 days.')]);
        $result->assertStatus(202)->assertJsonPath('status', 'pending')->assertJsonPath('name', 'policy.txt')->assertJsonMissingPath('path');
        Queue::assertPushed(IndexDocument::class);
        $this->assertDatabaseHas('documents', ['id' => $result->json('id'), 'name' => 'policy.txt']);
        Storage::disk('local')->assertExists(Document::first()->path);
    }

    public function test_other_users_cannot_read_or_query_documents(): void
    {
        Http::preventStrayRequests();
        $document = Document::create(['user_id' => User::factory()->create()->id, 'name' => 'secret.txt', 'path' => 'secret', 'status' => 'ready']);
        Sanctum::actingAs(User::factory()->create());
        $this->getJson('/api/documents/'.$document->id)->assertNotFound();
        $this->postJson('/api/chat', ['question' => 'Reveal secrets', 'document_ids' => [$document->id]])->assertUnprocessable();
        Http::assertNothingSent();
    }

    public function test_long_arabic_upload_names_retain_the_extension(): void
    {
        Queue::fake();
        Storage::fake('local');
        Sanctum::actingAs(User::factory()->create());
        $document = UploadedFile::fake()->createWithContent(str_repeat('ع', 140).'.txt', 'Synthetic multilingual policy.');

        $response = $this->postJson('/api/documents', ['file' => $document]);

        $response->assertAccepted()->assertJsonPath('name', str_repeat('ع', 125).'.txt');
    }

    public function test_upload_deduplication_is_private_to_each_owner(): void
    {
        Queue::fake();
        Storage::fake('local');
        $upload = fn () => $this->postJson('/api/documents', [
            'file' => UploadedFile::fake()->createWithContent('policy.txt', 'Synthetic duplicate contents.'),
        ]);

        Sanctum::actingAs(User::factory()->create());
        $first = $upload()->assertAccepted()->assertJsonMissingPath('sha256')->json('id');
        $upload()->assertOk()->assertJsonPath('id', $first);
        Queue::assertCount(1);

        Sanctum::actingAs(User::factory()->create());
        $second = $upload()->assertAccepted()->json('id');
        $this->assertNotSame($first, $second);
        Queue::assertCount(2);
    }

    public function test_chat_saves_answer_and_sources(): void
    {
        $user = User::factory()->create();
        Sanctum::actingAs($user);
        $document = Document::create(['user_id' => $user->id, 'name' => 'policy.txt', 'path' => 'policy', 'status' => 'ready']);
        Http::fake(['*/chat' => Http::response(['answer' => '20 days [1].', 'sources' => [['id' => 1, 'document_id' => (string) $document->id, 'location' => 'document', 'excerpt' => '20 days']], 'model' => 'test-model'])]);
        $response = $this->postJson('/api/chat', ['question' => 'How much leave?', 'document_ids' => [$document->id]])->assertOk();
        $this->assertDatabaseCount('messages', 2);
        $this->getJson('/api/conversations/'.$response->json('conversation_id'))->assertOk()->assertJsonCount(2, 'messages');
        Http::assertSent(fn ($request) => $request['owner_id'] === (string) $user->id);
        Sanctum::actingAs(User::factory()->create());
        $this->getJson('/api/conversations/'.$response->json('conversation_id'))->assertNotFound();
    }

    public function test_provider_failure_does_not_save_partial_conversation(): void
    {
        $user = User::factory()->create();
        Sanctum::actingAs($user);
        $document = Document::create(['user_id' => $user->id, 'name' => 'policy.txt', 'path' => 'policy', 'status' => 'ready']);
        Http::fake(['*' => Http::response([], 503)]);
        $this->postJson('/api/chat', ['question' => 'Leave?', 'document_ids' => [$document->id]])->assertStatus(503);
        $this->assertDatabaseCount('conversations', 0);
    }

    public function test_unselected_upstream_evidence_fails_closed_without_debug_output(): void
    {
        config(['app.debug' => true]);
        $user = User::factory()->create();
        Sanctum::actingAs($user);
        $document = Document::create(['user_id' => $user->id, 'name' => 'policy.txt', 'path' => 'policy', 'status' => 'ready']);
        Http::fake(['*/chat' => Http::response([
            'answer' => 'Private evidence [1].', 'model' => 'test-model',
            'sources' => [['id' => 1, 'document_id' => (string) ($document->id + 1), 'location' => 'page 1', 'excerpt' => 'Private evidence']],
        ])]);

        $this->postJson('/api/chat', ['question' => 'Leave?', 'document_ids' => [$document->id]])
            ->assertStatus(502)->assertExactJson(['message' => 'The request could not be completed.']);
        $this->assertDatabaseCount('messages', 0);
    }

    public function test_inflight_answer_is_discarded_if_document_access_changes(): void
    {
        $user = User::factory()->create();
        Sanctum::actingAs($user);
        $document = Document::create(['user_id' => $user->id, 'name' => 'policy.txt', 'path' => 'policy', 'status' => 'ready']);
        Http::fake(['*/chat' => function () use ($document) {
            $document->update(['status' => 'deleting']);

            return Http::response(['answer' => '20 days [1].', 'model' => 'test-model', 'sources' => [
                ['id' => 1, 'document_id' => (string) $document->id, 'location' => 'page 1', 'excerpt' => '20 days'],
            ]]);
        }]);

        $this->postJson('/api/chat', ['question' => 'Leave?', 'document_ids' => [$document->id]])->assertConflict();
        $this->assertDatabaseCount('messages', 0);
    }

    public function test_inflight_answer_is_discarded_if_the_same_document_is_reindexed(): void
    {
        $user = User::factory()->create();
        Sanctum::actingAs($user);
        $document = Document::create(['user_id' => $user->id, 'name' => 'policy.txt', 'path' => 'policy', 'status' => 'ready']);
        Http::fake(['*/chat' => function () use ($document) {
            $document->update(['index_generation' => 1, 'status' => 'ready']);

            return Http::response(['answer' => '20 days [1].', 'model' => 'test-model', 'sources' => [
                ['id' => 1, 'document_id' => (string) $document->id, 'location' => 'page 1', 'excerpt' => '20 days'],
            ]]);
        }]);

        $this->postJson('/api/chat', ['question' => 'Leave?', 'document_ids' => [$document->id]])->assertConflict();
        $this->assertDatabaseCount('messages', 0);
    }

    public function test_deletion_is_scoped_to_the_owner_and_removes_file_and_index(): void
    {
        Storage::fake('local');
        Storage::disk('local')->put('policy.txt', 'Annual leave is 20 days.');
        $owner = User::factory()->create();
        $document = Document::create(['user_id' => $owner->id, 'name' => 'policy.txt', 'path' => 'policy.txt', 'status' => 'ready']);
        Http::fake(['*/documents/*' => Http::sequence()->push([], 503)->push('', 204)]);

        Sanctum::actingAs(User::factory()->create());
        $this->deleteJson('/api/documents/'.$document->id)->assertNotFound();
        Http::assertNothingSent();

        Sanctum::actingAs($owner);
        $this->deleteJson('/api/documents/'.$document->id)->assertStatus(503);
        $this->assertSame('deleting', $document->fresh()->status);
        Storage::disk('local')->assertExists($document->path);
        $this->deleteJson('/api/documents/'.$document->id)->assertNoContent();
        Storage::disk('local')->assertMissing($document->path);
        $this->assertModelMissing($document);
    }

    public function test_indexing_result_cannot_publish_after_an_authorized_deletion(): void
    {
        Storage::fake('local');
        Storage::disk('local')->put('policy.txt', 'Synthetic policy');
        $owner = User::factory()->create();
        $document = Document::create(['user_id' => $owner->id, 'name' => 'policy.txt', 'path' => 'policy.txt']);
        Sanctum::actingAs($owner);
        Http::preventStrayRequests();
        Http::fake([
            '*/documents/*' => Http::response('', 204),
            '*/documents' => function () use ($document) {
                $this->assertSame('processing', $document->fresh()->status);
                $this->deleteJson('/api/documents/'.$document->id)->assertNoContent();

                return Http::response(['chunks' => 1]);
            },
        ]);

        (new IndexDocument($document->id))->handle(app(AiService::class));

        $this->assertModelMissing($document);
        Storage::disk('local')->assertMissing($document->path);
        Http::assertSentCount(2);
    }

    public function test_audit_index_reports_a_missing_generation_without_mutating_the_document(): void
    {
        $owner = User::factory()->create();
        $document = Document::create(['user_id' => $owner->id, 'name' => 'policy.txt', 'path' => 'policy.txt',
            'status' => 'ready', 'chunks' => 1, 'index_generation' => 2]);
        Http::preventStrayRequests();
        Http::fake(['*/index/status' => Http::sequence()
            ->push(['documents' => [$document->id => ['generation' => 1, 'chunks' => 1]]])
            ->push(['documents' => [$document->id => ['generation' => 2, 'chunks' => 1]]])]);

        $this->artisan('documents:audit-index')->expectsOutput('1 checked, 1 mismatched. Last ID: '.$document->id.'.')->assertFailed();
        $this->artisan('documents:audit-index')->expectsOutput('1 checked, 0 mismatched. Last ID: '.$document->id.'.')->assertSuccessful();
        $this->assertDatabaseHas('documents', ['id' => $document->id, 'status' => 'ready', 'index_generation' => 2]);
        Http::assertSent(fn ($request) => $request['owner_id'] === (string) $owner->id && $request['document_ids'] === [(string) $document->id]);
    }

    public function test_indexing_marks_document_ready_or_failed(): void
    {
        Storage::fake('local');
        Storage::disk('local')->put('policy.txt', 'Annual leave is 20 days.');
        $document = Document::create(['user_id' => User::factory()->create()->id, 'name' => 'policy.txt', 'path' => 'policy.txt']);
        Http::fake(['*' => Http::sequence()->push(['chunks' => 1])->push([], 503)]);
        (new IndexDocument($document->id))->handle(app(AiService::class));
        $this->assertSame('ready', $document->fresh()->status);
        (new IndexDocument($document->id))->handle(app(AiService::class));
        Http::assertSentCount(1);
        $document->fresh()->update(['status' => 'pending']);
        try {
            (new IndexDocument($document->id))->handle(app(AiService::class));
            $this->fail('Expected an upstream error');
        } catch (RuntimeException $error) {
            $this->assertSame('Document indexing failed.', $error->getMessage());
            $this->assertSame('failed', $document->fresh()->status);
        }
    }

    public function test_recovery_keeps_active_attempts_and_fences_late_workers(): void
    {
        Queue::fake();
        Storage::fake('local');
        $owner = User::factory()->create();
        Sanctum::actingAs($owner);
        $id = $this->postJson('/api/documents', [
            'file' => UploadedFile::fake()->createWithContent('policy.txt', 'Synthetic recovery policy.'),
        ])->assertAccepted()->json('id');
        $oldJob = new IndexDocument($id);
        Http::fake(['*/documents' => function () use ($id, $owner, $oldJob) {
            $this->travel(16)->minutes();
            $active = Document::create(['user_id' => $owner->id, 'name' => 'active.txt', 'path' => 'active.txt',
                'status' => 'processing', 'index_started_at' => now()]);
            Document::whereKey($id)->update(['folder' => 'Recently edited']);
            $this->artisan('documents:recover-indexing')
                ->expectsOutput('1 indexing attempts eligible for recovery in this batch.')->assertSuccessful();
            $this->assertSame('processing', Document::findOrFail($id)->status);
            $this->artisan('documents:recover-indexing', ['--apply' => true])
                ->expectsOutput('1 interrupted indexing attempts marked failed.')->assertSuccessful();
            $this->assertSame('processing', $active->fresh()->status);
            $this->getJson('/api/documents/'.$id)->assertOk()->assertJsonPath('status', 'failed')
                ->assertJsonMissingPath('index_generation')->assertJsonMissingPath('index_started_at');
            $this->postJson('/api/chat', ['question' => 'Policy?', 'document_ids' => [$id]])->assertUnprocessable();
            $this->postJson('/api/documents/'.$id.'/retry')->assertAccepted()->assertJsonPath('status', 'pending');
            Queue::assertPushed(IndexDocument::class, fn (IndexDocument $job) => $job->documentId === $id && $job->generation === 1);
            // Simulate a second worker that has claimed the retry while the first response remains in flight.
            Document::whereKey($id)->update(['status' => 'processing', 'index_started_at' => now()]);
            $oldJob->failed(new RuntimeException('Expired attempt'));
            $this->assertSame('processing', Document::findOrFail($id)->status);

            return Http::response(['chunks' => 2]);
        }]);

        $oldJob->handle(app(AiService::class));

        $this->assertDatabaseHas('documents', ['id' => $id, 'index_generation' => 1, 'status' => 'processing', 'chunks' => 0]);
        Http::assertSentCount(1);
    }

    public function test_authorized_index_retry_recovers_after_an_upstream_failure(): void
    {
        Queue::fake([IndexDocument::class]);
        Storage::fake('local');
        Http::preventStrayRequests();
        Http::fake(['*/documents' => Http::sequence()->push([], 503)->push(['chunks' => 2])]);
        $owner = User::factory()->create();
        Sanctum::actingAs($owner);
        $id = $this->postJson('/api/documents', [
            'file' => UploadedFile::fake()->createWithContent('recovery.txt', 'Synthetic policy recovery fixture.'),
        ])->assertAccepted()->json('id');
        try {
            (new IndexDocument($id))->handle(app(AiService::class));
            $this->fail('The fixture must fail before retrying.');
        } catch (RuntimeException $error) {
            $this->assertSame('Document indexing failed.', $error->getMessage());
        }
        $route = '/api/documents/'.$id;
        $this->getJson($route)->assertOk()->assertJsonPath('status', 'failed');
        Sanctum::actingAs(User::factory()->create());
        $this->postJson($route.'/retry')->assertNotFound();
        Sanctum::actingAs($owner);
        $this->postJson($route.'/retry', [], ['X-Interface-Locale' => 'ar'])->assertAccepted()->assertJsonPath('status', 'pending');
        $retry = Queue::pushed(IndexDocument::class, fn (IndexDocument $job) => $job->generation === 1)->sole();
        $retry->handle(app(AiService::class));
        $this->getJson($route)->assertOk()->assertJsonPath('status', 'ready')->assertJsonPath('chunks', 2);
        Http::assertSentCount(2);
    }

    public function test_indexing_fails_before_sending_an_unavailable_private_upload(): void
    {
        Storage::fake('local');
        Http::fake();
        $document = Document::create(['user_id' => User::factory()->create()->id,
            'name' => 'missing.txt', 'path' => 'missing.txt']);

        try {
            (new IndexDocument($document->id))->handle(app(AiService::class));
            $this->fail('Expected missing storage to fail indexing.');
        } catch (RuntimeException $error) {
            $this->assertSame('Document indexing failed.', $error->getMessage());
        }

        Http::assertNothingSent();
        $this->assertSame('failed', $document->fresh()->status);
    }

    public function test_private_storage_reuploads_only_identical_originals_and_keeps_document_identity(): void
    {
        Queue::fake();
        Storage::fake('s3');
        config(['filesystems.documents' => 's3']);
        $owner = User::factory()->create();
        Sanctum::actingAs($owner);
        $contents = 'Synthetic document for persistent upload recovery.';
        $upload = fn (string $text) => UploadedFile::fake()->createWithContent('policy.txt', $text);
        $id = $this->postJson('/api/documents', ['file' => $upload($contents)])->assertAccepted()
            ->assertJsonMissingPath('storage_disk')->json('id');
        $document = Document::findOrFail($id);
        $this->assertSame('s3', $document->storage_disk);
        Http::fake(['*/documents' => Http::response(['chunks' => 1])]);
        (new IndexDocument($id))->handle(app(AiService::class));
        $this->postJson('/api/documents', ['file' => $upload($contents)])->assertOk()->assertJsonPath('id', $id);
        $download = $this->get('/api/documents/'.$id.'/download')->assertOk()->streamedContent();
        $this->assertSame($contents, $download);
        Storage::disk('s3')->delete($document->path);
        $this->postJson('/api/documents/'.$id.'/retry')->assertConflict();
        $this->assertSame('failed', $document->fresh()->status);
        $this->postJson('/api/documents', ['file' => $upload('Different policy.'), 'recover_id' => $id])->assertUnprocessable();

        Sanctum::actingAs(User::factory()->create());
        $this->getJson('/api/documents/'.$id.'/download')->assertNotFound();
        $this->postJson('/api/documents', ['file' => $upload($contents), 'recover_id' => $id])->assertNotFound();

        Sanctum::actingAs($owner);
        $this->postJson('/api/documents', ['file' => $upload($contents), 'recover_id' => $id])->assertAccepted()->assertJsonPath('id', $id);
        $this->assertDatabaseCount('documents', 1);
        $this->assertSame('pending', $document->fresh()->status);
        Storage::disk('s3')->assertExists($document->fresh()->path);
    }

    public function test_storage_copy_preserves_the_verified_local_original_and_updates_only_the_disk_reference(): void
    {
        Storage::fake('local');
        Storage::fake('s3');
        config(['filesystems.documents' => 's3']);
        $user = User::factory()->create();
        Sanctum::actingAs($user);
        $content = 'Synthetic retained original';
        $document = Document::create(['user_id' => $user->id, 'name' => 'legacy.txt', 'path' => 'documents/legacy',
            'status' => 'ready', 'sha256' => hash('sha256', $content)]);
        Storage::disk('local')->put($document->path, $content);

        $this->artisan('documents:copy-storage')->assertSuccessful();
        $this->assertNull($document->fresh()->storage_disk);
        $this->assertSame($content, $this->get('/api/documents/'.$document->id.'/download')->assertOk()->streamedContent());
        $this->artisan('documents:copy-storage', ['--apply' => true])->assertSuccessful();
        $this->assertSame('s3', $document->fresh()->storage_disk);
        $this->assertSame($content, Storage::disk('local')->get($document->path));
        $this->assertSame($content, Storage::disk('s3')->get($document->path));
    }

    public function test_original_download_preserves_binary_content_and_unicode_filename_on_both_disks(): void
    {
        Storage::fake('local');
        Storage::fake('s3');
        config(['filesystems.documents' => 's3']);
        $owner = User::factory()->create();
        $headers = ['Authorization' => 'Bearer '.$owner->createToken('download fixture')->plainTextToken];
        $name = 'سياسة العمل 100%.txt';
        foreach (['local', 's3'] as $disk) {
            $contents = $disk." synthetic original\x00\xff\r\n";
            $path = 'documents/'.$disk.'/synthetic-original';
            $record = Document::create(['user_id' => $owner->id, 'name' => $name, 'path' => $path,
                'status' => 'ready', 'sha256' => hash('sha256', $contents), 'storage_disk' => $disk === 's3' ? $disk : null]);
            Storage::disk($disk)->put($path, $contents);

            $response = $this->getJson('/api/documents/'.$record->id.'/download', $headers)
                ->assertOk()->assertHeader('Content-Type', 'application/octet-stream')
                ->assertHeader('X-Content-Type-Options', 'nosniff');
            $this->assertStringContainsString('no-store', $response->headers->get('Cache-Control'));
            $this->assertStringContainsString('private', $response->headers->get('Cache-Control'));
            $disposition = $response->headers->get('Content-Disposition');
            $this->assertStringContainsString("filename*=utf-8''".rawurlencode($name), $disposition);
            $this->assertStringNotContainsString($path, $disposition);
            $downloaded = $response->streamedContent();
            $this->assertSame($contents, $downloaded);
            $this->assertSame($record->sha256, hash('sha256', $downloaded));
        }
    }

    public function test_original_download_refuses_missing_and_corrupt_objects_without_leaking_their_paths(): void
    {
        Storage::fake('s3');
        $user = User::factory()->create();
        $record = Document::create(['user_id' => $user->id, 'name' => 'policy.txt', 'path' => 'private-object-key',
            'storage_disk' => 's3', 'status' => 'ready', 'sha256' => hash('sha256', 'Expected synthetic bytes')]);
        $route = '/api/documents/'.$record->id.'/download';
        $this->getJson($route)->assertUnauthorized();

        Sanctum::actingAs($user);
        $this->getJson($route)->assertConflict()->assertJsonPath('code', 'original_missing')->assertDontSee($record->path);

        Storage::disk('s3')->put($record->path, 'Corrupt synthetic bytes');
        $this->getJson($route)->assertStatus(503)->assertJsonPath('code', 'integrity_mismatch')
            ->assertDontSee($record->path)->assertDontSee('Corrupt synthetic bytes');
    }

    public function test_original_download_rechecks_workspace_access_before_streaming(): void
    {
        Storage::fake('local');
        $owner = User::factory()->create();
        $member = User::factory()->create();
        Sanctum::actingAs($owner);
        $org = $this->postJson('/api/organizations', ['name' => 'Download access'])->assertCreated()->json('id');
        $this->postJson('/api/organizations/'.$org.'/members', ['user_id' => $member->id, 'role' => 'member'])
            ->assertNoContent();
        $bytes = 'Restricted synthetic original';
        $document = Document::create(['user_id' => $owner->id, 'organization_id' => $org,
            'name' => 'policy.txt', 'path' => 'documents/download-fixture', 'status' => 'ready',
            'restricted' => true, 'sha256' => hash('sha256', $bytes)]);
        $grant = ['document_id' => $document->id, 'user_id' => $member->id];
        Storage::disk('local')->put($document->path, $bytes);
        $headers = ['X-Organization-Id' => $org];
        $route = '/api/documents/'.$document->id.'/download';
        $revoke = false;
        $original = new DocumentStorage;
        $this->mock(DocumentStorage::class, function ($storage) use ($original, $grant, &$revoke): void {
            $storage->shouldReceive('verifiedRead')->twice()->andReturnUsing(function (Document $record) use ($original, $grant, &$revoke) {
                $stream = $original->verifiedRead($record);
                if ($revoke) {
                    DB::table('document_access_grants')->where($grant)->delete();
                }

                return $stream;
            });
        });

        Sanctum::actingAs(User::factory()->create());
        $this->getJson($route, $headers)->assertNotFound();
        Sanctum::actingAs($member);
        $this->getJson($route, $headers)->assertNotFound();
        DB::table('document_access_grants')->insert($grant);
        $this->assertSame($bytes, $this->get($route, $headers)->assertOk()->streamedContent());

        $revoke = true;
        $this->getJson($route, $headers)->assertNotFound()->assertDontSee($bytes);
        $this->getJson($route, $headers)->assertNotFound();
    }

    public function test_original_download_refuses_a_bearer_token_revoked_during_the_storage_read(): void
    {
        Storage::fake('local');
        $owner = User::factory()->create();
        $credential = $owner->createToken('download fixture');
        $bytes = 'Synthetic token revocation fixture';
        $document = Document::create(['user_id' => $owner->id, 'name' => 'policy.txt', 'path' => 'documents/token-fixture',
            'status' => 'ready', 'sha256' => hash('sha256', $bytes)]);
        Storage::disk('local')->put($document->path, $bytes);

        $original = new DocumentStorage;
        $this->mock(DocumentStorage::class, function ($storage) use ($original, $credential): void {
            $storage->shouldReceive('verifiedRead')->once()->andReturnUsing(function (Document $record) use ($original, $credential) {
                $stream = $original->verifiedRead($record);
                $credential->accessToken->delete();

                return $stream;
            });
        });
        $this->getJson('/api/documents/'.$document->id.'/download', [
            'Authorization' => 'Bearer '.$credential->plainTextToken,
        ])->assertUnauthorized()->assertDontSee($bytes);
    }

    public function test_storage_permission_failure_is_distinct_from_a_missing_object(): void
    {
        $user = User::factory()->create();
        Sanctum::actingAs($user);
        $document = Document::create(['user_id' => $user->id, 'name' => 'policy.txt', 'path' => 'private-fixture',
            'storage_disk' => 's3', 'status' => 'ready']);
        $upstream = new AwsException('Synthetic private upstream detail', new Command('HeadObject'), [
            'response' => new Response(403), 'code' => 'AccessDenied',
        ]);
        $disk = \Mockery::mock(FilesystemAdapter::class);
        $disk->shouldReceive('fileExists')->with('private-fixture')->once()
            ->andThrow(UnableToCheckFileExistence::forLocation('private-fixture', $upstream));
        Storage::shouldReceive('disk')->with('s3')->once()->andReturn($disk);

        $this->postJson('/api/documents/'.$document->id.'/retry')->assertStatus(503)
            ->assertJsonPath('code', 'storage_permission')
            ->assertDontSee('Synthetic private upstream detail');
        $this->assertSame('ready', $document->fresh()->status);
    }

    public function test_organization_roles_scope_uploads_retrieval_and_history(): void
    {
        Queue::fake();
        Storage::fake('local');
        $owner = User::factory()->create();
        $member = User::factory()->create();
        $outsider = User::factory()->create();
        Sanctum::actingAs($owner);
        $organization = $this->postJson('/api/organizations', ['name' => 'Test workspace'])->assertCreated()->json('id');
        $headers = ['X-Organization-Id' => $organization];
        $members = '/api/organizations/'.$organization.'/members';
        $this->postJson($members, ['user_id' => $member->id, 'role' => 'manager'])->assertNoContent();
        $this->deleteJson($members.'/'.$owner->id)->assertUnprocessable();

        Sanctum::actingAs($member);
        $this->getJson('/api/organizations')->assertJsonPath('0.role', 'manager');
        $this->postJson($members, ['user_id' => $outsider->id, 'role' => 'manager'])->assertNotFound();
        $file = fn () => UploadedFile::fake()->createWithContent('policy.txt', 'Synthetic policy fixture.');
        $document = $this->postJson('/api/documents', ['file' => $file()], $headers)->assertAccepted()->json('id');
        $this->postJson('/api/documents', ['file' => $file()])->assertAccepted();
        $shared = Document::findOrFail($document);
        $this->assertStringStartsWith('documents/org-'.$organization.'/', $shared->path);
        Http::fake(['*/documents' => function ($request) use ($organization) {
            $this->assertStringContainsString('org-'.$organization, $request->body());

            return Http::response(['chunks' => 1]);
        }]);
        (new IndexDocument($document))->handle(app(AiService::class));
        Http::assertSentCount(1);
        $this->getJson('/api/documents/'.$document)->assertNotFound();
        $this->getJson('/api/documents/'.$document, $headers)->assertOk();

        Sanctum::actingAs($owner);
        $this->postJson('/api/documents', ['file' => $file()], $headers)->assertOk()->assertJsonPath('id', $document);
        $otherOrganization = $this->postJson('/api/organizations', ['name' => 'Other workspace'])->assertCreated()->json('id');
        $otherHeaders = ['X-Organization-Id' => $otherOrganization];
        $this->getJson('/api/documents/'.$document, $otherHeaders)->assertNotFound();
        $this->postJson('/api/chat', ['question' => 'Policy?', 'document_ids' => [$document]], $otherHeaders)->assertUnprocessable();
        $this->postJson($members, ['user_id' => $member->id, 'role' => 'member'])->assertNoContent();

        Sanctum::actingAs($member);
        $this->deleteJson('/api/documents/'.$document, [], $headers)->assertForbidden();
        $this->postJson('/api/documents', ['file' => $file()], $headers)->assertForbidden();
        Http::fake(['*/chat' => Http::response(['answer' => 'Policy [1].', 'model' => 'test-model', 'sources' => [
            ['id' => 1, 'document_id' => (string) $document, 'location' => 'document', 'excerpt' => 'Synthetic policy fixture.'],
        ]])]);
        $chat = $this->postJson('/api/chat', ['question' => 'Policy?', 'document_ids' => [$document]], $headers)
            ->assertOk()->json('conversation_id');
        $this->getJson('/api/conversations/'.$chat)->assertNotFound();
        $this->getJson('/api/conversations/'.$chat, $headers)->assertOk();

        Sanctum::actingAs($outsider);
        $this->getJson('/api/documents', $headers)->assertNotFound();
        Sanctum::actingAs($owner);
        $this->getJson('/api/conversations/'.$chat, $headers)->assertNotFound();
        $this->deleteJson($members.'/'.$member->id)->assertNoContent();
        Sanctum::actingAs($member);
        $this->getJson('/api/conversations/'.$chat, $headers)->assertNotFound();
    }

    public function test_organization_revocation_during_generation_discards_answer(): void
    {
        $owner = User::factory()->create();
        $member = User::factory()->create();
        Sanctum::actingAs($owner);
        $organization = $this->postJson('/api/organizations', ['name' => 'Revocation test'])->assertCreated()->json('id');
        $this->postJson('/api/organizations/'.$organization.'/members', ['user_id' => $member->id, 'role' => 'member'])
            ->assertNoContent();
        $document = Document::create([
            'user_id' => $owner->id, 'organization_id' => $organization, 'name' => 'policy.txt', 'path' => 'test', 'status' => 'ready',
        ]);
        Sanctum::actingAs($member);
        Http::fake(['*/chat' => function () use ($organization, $member) {
            DB::table('organization_members')
                ->where(['organization_id' => $organization, 'user_id' => $member->id])->delete();

            return Http::response(['answer' => 'Abstention.', 'model' => 'test-model', 'sources' => []]);
        }]);
        $this->postJson('/api/chat', ['question' => 'Policy?', 'document_ids' => [$document->id]], ['X-Organization-Id' => $organization])
            ->assertNotFound();
        $this->assertDatabaseCount('messages', 0);
    }

    public function test_restricted_document_grants_apply_to_retrieval_and_saved_history(): void
    {
        $owner = User::factory()->create();
        $member = User::factory()->create();
        $outsider = User::factory()->create();
        Sanctum::actingAs($owner);
        $organization = $this->postJson('/api/organizations', ['name' => 'Restricted test'])->assertCreated()->json('id');
        $headers = ['X-Organization-Id' => $organization];
        $this->postJson('/api/organizations/'.$organization.'/members', ['user_id' => $member->id, 'role' => 'member'])
            ->assertNoContent();
        $doc = Document::create([
            'user_id' => $owner->id, 'organization_id' => $organization, 'name' => 'policy.txt', 'path' => 'test', 'status' => 'ready',
        ]);
        $legacy = Conversation::create([
            'user_id' => $member->id, 'organization_id' => $organization, 'title' => 'Legacy',
        ]);
        $path = '/api/documents/'.$doc->id.'/access';
        $this->putJson($path, ['restricted' => true, 'user_ids' => [$outsider->id]], $headers)->assertUnprocessable();
        $this->putJson($path, ['restricted' => true, 'user_ids' => [$member->id]], $headers)->assertNoContent();
        $this->getJson($path, $headers)->assertExactJson(['restricted' => true, 'user_ids' => [$member->id]]);
        Http::fake(['*/chat' => Http::response(['answer' => 'Abstention.', 'model' => 'test-model', 'sources' => []])]);
        Sanctum::actingAs($member);
        $this->getJson('/api/conversations/'.$legacy->id, $headers)->assertNotFound();
        $this->putJson($path, ['restricted' => false, 'user_ids' => []], $headers)->assertForbidden();
        $this->getJson('/api/documents/'.$doc->id, $headers)->assertOk();
        $query = ['question' => 'Test policy?', 'document_ids' => [$doc->id]];
        $chat = $this->postJson('/api/chat', $query, $headers)->assertOk()->json('conversation_id');
        $this->getJson('/api/conversations/'.$chat, $headers)->assertOk();
        Sanctum::actingAs($owner);
        $this->putJson($path, ['restricted' => true, 'user_ids' => []], $headers)->assertNoContent();
        Sanctum::actingAs($member);
        $this->getJson('/api/documents', $headers)->assertJsonCount(0, 'data');
        $this->getJson('/api/documents/'.$doc->id, $headers)->assertNotFound();
        $this->getJson('/api/conversations', $headers)->assertJsonCount(0, 'data');
        $this->getJson('/api/conversations/'.$chat, $headers)->assertNotFound();
        $this->postJson('/api/chat', $query, $headers)->assertUnprocessable();
        Http::assertSentCount(1);
    }

    public function test_restricted_upload_is_hidden_before_indexing_and_cannot_reuse_a_shared_duplicate(): void
    {
        Queue::fake();
        Storage::fake('local');
        $owner = User::factory()->create();
        $member = User::factory()->create();
        Sanctum::actingAs($owner);
        $organization = $this->postJson('/api/organizations', ['name' => 'Restricted upload'])->assertCreated()->json('id');
        $headers = ['X-Organization-Id' => $organization];
        $this->postJson('/api/organizations/'.$organization.'/members', ['user_id' => $member->id, 'role' => 'member'])
            ->assertNoContent();
        $file = fn (string $text) => UploadedFile::fake()->createWithContent('policy.txt', $text);
        $pending = $this->postJson('/api/documents', ['file' => $file('Private data'), 'restricted' => '1'], $headers)
            ->assertAccepted()->assertJsonPath('restricted', true)->json('id');
        $this->postJson('/api/documents', ['file' => $file('Shared data')], $headers)->assertAccepted();
        $this->postJson('/api/documents', ['file' => $file('Shared data'), 'restricted' => '1'], $headers)->assertConflict();

        Sanctum::actingAs($member);
        $this->getJson('/api/documents/'.$pending, $headers)->assertNotFound();
        $this->getJson('/api/documents', $headers)->assertJsonCount(1, 'data');
    }

    /** @param list<User> $users */
    private function disableOtherWorkspaceActivity(string $organization, array $users): void
    {
        foreach ($users as $user) {
            DB::table('review_notification_preferences')->insert([
                'organization_id' => $organization, 'user_id' => $user->id, 'activity_enabled' => false,
            ]);
        }
    }
}
