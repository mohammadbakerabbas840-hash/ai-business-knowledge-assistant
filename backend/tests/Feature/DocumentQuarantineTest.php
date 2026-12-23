<?php

namespace Tests\Feature;

use App\Jobs\IndexDocument;
use App\Models\Conversation;
use App\Models\Document;
use App\Models\User;
use App\Services\AiService;
use Illuminate\Foundation\Testing\RefreshDatabase;
use Illuminate\Http\UploadedFile;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Facades\Queue;
use Illuminate\Support\Facades\Schema;
use Illuminate\Support\Facades\Storage;
use Laravel\Sanctum\Sanctum;
use PHPUnit\Framework\Attributes\DataProvider;
use RuntimeException;
use Tests\TestCase;

class DocumentQuarantineTest extends TestCase
{
    use RefreshDatabase;

    private const ORIGINAL = 'Synthetic qualification policy. The allowance is 45 units.';

    protected function setUp(): void
    {
        parent::setUp();

        config(['ai.screening_mode' => 'required']);
        Http::preventStrayRequests();
        Queue::fake([IndexDocument::class]);
        Storage::fake('local');
    }

    private function fakeScreening(array $routes, int $generation = 0): void
    {
        Http::fake($routes + [
            '*/version' => Http::response(['protocol' => AiService::PROTOCOL, 'revision' => 'unidentified',
                'quarantine' => Document::screeningContract()]),
            '*/index/status' => fn ($request) => Http::response(['documents' => [
                $request['document_ids'][0] => ['generation' => $generation, 'chunks' => 1],
            ]]),
        ]);
    }

    private function upload(): Document
    {
        $id = $this->postJson('/api/documents', [
            'file' => UploadedFile::fake()->createWithContent('synthetic-policy.txt', self::ORIGINAL),
            'screening_state' => 'clean',
        ])->assertAccepted()->assertJsonPath('screening_state', 'pending')->json('id');

        return Document::findOrFail($id);
    }

    private function receipt(Document $document, array $overrides = []): string
    {
        return json_encode(array_replace([
            'owner' => (string) $document->user_id, 'document_id' => (string) $document->id,
            'sha256' => $document->sha256, 'generation' => $document->index_generation,
            'version' => (int) $document->version_number, 'policy' => Document::SCREENING_POLICY,
            'scanned_at' => now()->utc()->format(DATE_ATOM), 'signature_at' => now()->timestamp,
        ], $overrides), JSON_THROW_ON_ERROR);
    }

    private function index(Document $document, bool $fails = false): void
    {
        try {
            (new IndexDocument($document->id, $document->index_generation))->handle(app(AiService::class));
        } catch (RuntimeException $error) {
            if (! $fails) {
                throw $error;
            }
            $this->assertSame('Document indexing failed.', $error->getMessage());

            return;
        }
        $this->assertFalse($fails, 'The indexing attempt should have failed.');
    }

    private function approveFixture(Document $document): void
    {
        $document->update(['status' => 'ready', 'screening_state' => 'clean',
            'screened_sha256' => $document->sha256, 'screened_at' => now(),
            'screened_version' => $document->version_number, 'screened_generation' => $document->index_generation,
            'screening_signature_at' => now()->timestamp, 'screening_policy' => Document::SCREENING_POLICY]);
    }

    public function test_missing_old_malformed_or_mismatched_capabilities_prevent_dispatch(): void
    {
        Sanctum::actingAs(User::factory()->create());
        $document = $this->upload();
        Http::fake(['*/version' => Http::sequence()
            ->push(['protocol' => '1'])
            ->push(['protocol' => '2', 'quarantine' => 'malformed'])
            ->push(['protocol' => '2', 'quarantine' => array_replace(Document::screeningContract(), ['mode' => 'synthetic-local'])])
            ->push([], 503)]);
        for ($i = 0; $i < 4; $i++) {
            $document->fresh()->update(['status' => 'pending']);
            $this->index($document, fails: true);
        }
        Http::assertNotSent(fn ($request) => str_ends_with($request->url(), '/documents'));
    }

    public function test_stale_signature_and_future_receipt_cannot_publish(): void
    {
        Sanctum::actingAs(User::factory()->create());
        $document = $this->upload();
        $this->fakeScreening(['*/documents' => Http::sequence()
            ->push(['chunks' => 1], 200, ['X-Document-Screening' => $this->receipt($document, ['signature_at' => now()->subDays(2)->timestamp])])
            ->push(['chunks' => 1], 200, ['X-Document-Screening' => $this->receipt($document, ['scanned_at' => now()->addMinute()->utc()->format(DATE_ATOM)])])
            ->push(['chunks' => 1], 200, ['X-Document-Screening' => $this->receipt($document, ['policy' => 'old-policy'])])]);
        for ($i = 0; $i < 3; $i++) {
            $document->fresh()->update(['status' => 'pending']);
            $this->index($document, fails: true);
            $this->assertSame('scanner_failed', $document->fresh()->screening_state);
        }
    }

    public function test_spreadsheet_detection_survives_membership_loss_and_recovers_failed_index_revocation(): void
    {
        $owner = User::factory()->create();
        $member = User::factory()->create();
        Sanctum::actingAs($owner);
        $organization = $this->postJson('/api/organizations', ['name' => 'Synthetic qualification'])->assertCreated()->json('id');
        $headers = ['X-Organization-Id' => $organization];
        $this->postJson('/api/organizations/'.$organization.'/members', ['user_id' => $member->id, 'role' => 'member'])->assertNoContent();
        $content = "Team,Amount\nFinance,25\n";
        Storage::disk('local')->put('fixture.csv', $content);
        $document = Document::create(['organization_id' => $organization, 'user_id' => $owner->id, 'name' => 'fixture.csv',
            'path' => 'fixture.csv', 'sha256' => hash('sha256', $content)])->fresh();
        $this->approveFixture($document);
        $this->fakeScreening(['*/spreadsheet-analysis' => function () use ($organization, $member, $headers, $owner, $document) {
            Sanctum::actingAs($owner);
            $this->postJson('/api/documents/'.$document->id.'/retry', [], $headers)->assertAccepted();
            Sanctum::actingAs($member);
            DB::table('organization_members')->where('organization_id', $organization)->where('user_id', $member->id)->delete();

            return Http::response([], 422, ['X-Index-Error' => 'malware_detected', 'X-Screening-Revoked' => 'false']);
        }, '*/screening/revoke' => Http::sequence()->push([], 503)->push([], 204)]);
        Sanctum::actingAs($member);
        $route = '/api/documents/'.$document->id;
        $this->postJson($route.'/spreadsheet-analysis', [], $headers)->assertUnprocessable();
        $this->assertDatabaseHas('documents', ['id' => $document->id, 'screening_state' => 'infected', 'screening_revocation_pending' => true]);
        Sanctum::actingAs($owner);
        $this->getJson($route.'/download', $headers)->assertConflict();
        $this->postJson($route.'/retry', [], $headers)->assertConflict();
        $this->artisan('documents:recover-screening-revocations')->assertSuccessful();
        $this->assertDatabaseHas('documents', ['id' => $document->id, 'screening_state' => 'infected', 'screening_revocation_pending' => false]);
    }

    public function test_detection_crosses_same_original_retry_and_lost_acknowledgement_is_recoverable(): void
    {
        Sanctum::actingAs(User::factory()->create());
        $document = $this->upload();
        $this->fakeScreening(['*/documents' => function () use ($document) {
            $document->fresh()->update(['index_generation' => 1, 'status' => 'processing']);

            return Http::response([], 422, ['X-Index-Error' => 'malware_detected']);
        }, '*/screening/revoke' => Http::sequence()->push([], 503)->push([], 204)]);
        $this->index($document, fails: true);
        $this->assertDatabaseHas('documents', ['id' => $document->id, 'index_generation' => 1,
            'status' => 'failed', 'screening_state' => 'infected', 'screening_revocation_pending' => true]);
        $this->postJson('/api/documents/'.$document->id.'/retry')->assertConflict();
        $this->artisan('documents:recover-screening-revocations')->assertSuccessful();
        $this->assertDatabaseHas('documents', ['id' => $document->id, 'screening_state' => 'infected',
            'screening_revocation_pending' => false]);
    }

    public function test_organization_ingestion_quarantines_and_records_failure_together(): void
    {
        $owner = User::factory()->create();
        Sanctum::actingAs($owner);
        $organization = $this->postJson('/api/organizations', ['name' => 'Synthetic review'])->assertCreated()->json('id');
        $id = $this->postJson('/api/documents', [
            'file' => UploadedFile::fake()->createWithContent('synthetic-policy.txt', self::ORIGINAL),
        ], ['X-Organization-Id' => $organization])->assertAccepted()->json('id');
        $this->fakeScreening(['*/documents' => Http::response([], 422, [
            'X-Index-Error' => 'malware_detected', 'X-Screening-Revoked' => 'true',
        ])]);
        $this->index(Document::findOrFail($id), fails: true);
        $this->assertDatabaseHas('documents', ['id' => $id, 'status' => 'failed', 'screening_state' => 'infected',
            'screening_revocation_pending' => false]);
        $this->assertDatabaseHas('review_notifications', ['organization_id' => $organization, 'user_id' => $owner->id,
            'activity_document_id' => $id, 'activity_action' => 'document_index_failed']);
    }

    public function test_late_clean_worker_cannot_overwrite_an_infected_original(): void
    {
        Sanctum::actingAs(User::factory()->create());
        $document = $this->upload();
        $this->fakeScreening(['*/documents' => function () use ($document) {
            $document->fresh()->update([...Document::resetScreening('infected'), 'status' => 'failed']);

            return Http::response(['chunks' => 1], 200, ['X-Document-Screening' => $this->receipt($document)]);
        }]);
        $this->index($document);
        $this->assertDatabaseHas('documents', ['id' => $document->id, 'screening_state' => 'infected', 'status' => 'failed']);
        $this->getJson('/api/documents/'.$document->id.'/download')->assertConflict();
    }

    public static function detectionOverlapCases(): array
    {
        return [
            'changed bytes' => [['index_generation' => 1, 'sha256' => str_repeat('c', 64)]],
            'replacement' => [['version_number' => 2, 'sha256' => str_repeat('a', 64)]],
            'deletion' => [['status' => 'deleting']],
        ];
    }

    #[DataProvider('detectionOverlapCases')]
    public function test_stale_spreadsheet_detection_does_not_quarantine_a_changed_document(array $changes): void
    {
        $owner = User::factory()->create();
        Sanctum::actingAs($owner);
        $content = "Team,Amount\nFinance,25\n";
        Storage::disk('local')->put('fixture.csv', $content);
        $document = Document::create(['user_id' => $owner->id, 'name' => 'fixture.csv', 'path' => 'fixture.csv',
            'sha256' => hash('sha256', $content)])->fresh();
        $this->approveFixture($document);
        $this->fakeScreening(['*/spreadsheet-analysis' => function () use ($document, $changes) {
            $document->update($changes);

            return Http::response([], 422, ['X-Index-Error' => 'malware_detected', 'X-Screening-Revoked' => 'false']);
        }]);
        $this->postJson('/api/documents/'.$document->id.'/spreadsheet-analysis')->assertUnprocessable();
        $this->assertDatabaseHas('documents', ['id' => $document->id, 'screening_state' => 'clean',
            'screening_revocation_pending' => false, ...$changes]);
        Http::assertNotSent(fn ($request) => str_ends_with($request->url(), '/screening/revoke'));
    }

    public function test_reports_reject_completed_rescreen_overlap_and_history_requires_original_identity(): void
    {
        $owner = User::factory()->create();
        Sanctum::actingAs($owner);
        $document = $this->upload();
        $this->approveFixture($document);
        $answer = ['answer' => 'Synthetic [1].', 'model' => 'local-excerpts', 'sources' => [[
            'id' => 1, 'document_id' => (string) $document->id, 'location' => 'page 1', 'excerpt' => 'Synthetic.',
        ]]];
        $this->fakeScreening(['*/chat' => function () use ($document, $answer) {
            $document->update(['index_generation' => 1, 'screened_generation' => 1]);

            return Http::response($answer);
        }]);
        $this->postJson('/api/reports', ['template' => 'executive', 'document_ids' => [$document->id]])->assertConflict();
        $this->assertDatabaseCount('business_reports', 0);
        $tracked = Conversation::create(['user_id' => $owner->id, 'title' => 'Synthetic', 'tracks_access' => true]);
        DB::table('conversation_documents')->insert(['conversation_id' => $tracked->id, 'document_id' => $document->id]);
        $this->getJson('/api/conversations/'.$tracked->id)->assertNotFound();
        DB::table('conversation_documents')->where('conversation_id', $tracked->id)->update([
            'source_sha256' => $document->sha256, 'source_version' => $document->version_number,
        ]);
        $this->getJson('/api/conversations/'.$tracked->id)->assertOk();
        $document->update(['screened_at' => now()->subDays(8)]);
        $this->getJson('/api/conversations/'.$tracked->id)->assertNotFound();
        $this->getJson('/api/documents/'.$document->id.'/download')->assertConflict();
    }

    public function test_response_cannot_be_saved_after_fastapi_revokes_before_relational_reconciliation(): void
    {
        Sanctum::actingAs(User::factory()->create());
        $document = $this->upload();
        $this->approveFixture($document);
        $answer = ['answer' => 'Synthetic [1].', 'model' => 'local-excerpts', 'sources' => [[
            'id' => 1, 'document_id' => (string) $document->id, 'location' => 'page 1', 'excerpt' => 'Synthetic.',
        ]]];
        $this->fakeScreening(['*/chat' => Http::response($answer), '*/index/status' => Http::response(['documents' => []])]);
        $this->postJson('/api/chat', ['question' => 'What is the allowance?', 'document_ids' => [$document->id]])->assertConflict();
        $this->postJson('/api/reports', ['template' => 'executive', 'document_ids' => [$document->id]])->assertConflict();
        $this->assertDatabaseCount('conversations', 0);
        $this->assertDatabaseCount('business_reports', 0);
        $this->assertSame('clean', $document->fresh()->screening_state);
    }

    public function test_clean_verdict_authorizes_only_the_bound_original_and_version(): void
    {
        $owner = User::factory()->create();
        Sanctum::actingAs($owner);
        $document = $this->upload();
        $route = '/api/documents/'.$document->id;
        $this->getJson($route.'/download')->assertConflict();
        $this->fakeScreening(['*/documents' => Http::response(['chunks' => 1], 200, [
            'X-Document-Screening' => $this->receipt($document),
        ])]);
        $this->index($document);
        $this->assertDatabaseHas('documents', ['id' => $document->id, 'status' => 'ready', 'screening_state' => 'clean',
            'screened_sha256' => hash('sha256', self::ORIGINAL), 'screened_version' => 1, 'screened_generation' => 0]);
        $this->assertSame(self::ORIGINAL, $this->getJson($route.'/download')->assertOk()->streamedContent());
        Sanctum::actingAs(User::factory()->create());
        $this->getJson($route.'/download')->assertNotFound();
        Sanctum::actingAs($owner);
        Storage::disk('local')->put($document->path, 'Changed synthetic document.');
        $this->getJson($route.'/download')->assertServiceUnavailable()->assertJsonPath('code', 'integrity_mismatch');
        $document->update(['index_generation' => 1]);
        $this->getJson($route.'/download')->assertConflict();
        $this->postJson('/api/chat', ['question' => 'What is the allowance?', 'document_ids' => [$document->id]])->assertUnprocessable();
        $this->postJson('/api/search', ['query' => 'synthetic'])->assertOk()->assertJsonPath('documents', []);
        Http::assertSentCount(3);
        Http::assertSent(fn ($request) => str_ends_with($request->url(), '/index/status')
            && ((array) $request->data()['screening'])[$document->id] === $document->sha256.':1:0');
        Http::assertSent(fn ($request) => str_ends_with($request->url(), '/quarantine/v2/documents'));
    }

    public function test_infected_duplicate_cannot_retry_download_generate_or_restore(): void
    {
        Sanctum::actingAs(User::factory()->create());
        $document = $this->upload();
        $this->fakeScreening(['*/documents' => Http::response([], 422, ['X-Index-Error' => 'malware_detected']),
            '*/documents/*' => Http::response([], 204)]);
        $this->index($document, fails: true);
        $route = '/api/documents/'.$document->id;
        $this->assertDatabaseHas('documents', ['id' => $document->id, 'status' => 'failed', 'screening_state' => 'infected']);
        $this->postJson('/api/documents', [
            'file' => UploadedFile::fake()->createWithContent('duplicate.txt', self::ORIGINAL),
        ])->assertOk()->assertJsonPath('id', $document->id)->assertJsonPath('screening_state', 'infected');
        $this->postJson($route.'/retry')->assertConflict();
        $this->getJson($route.'/download')->assertConflict();
        $this->postJson('/api/chat', ['question' => 'What is the allowance?', 'document_ids' => [$document->id]])->assertUnprocessable();
        $this->postJson($route.'/spreadsheet-analysis')->assertNotFound();
        $this->deleteJson($route)->assertNoContent();
        Storage::disk('local')->assertMissing($document->path);
    }

    public function test_legacy_and_failed_screening_remain_quarantined_until_a_current_valid_receipt(): void
    {
        Sanctum::actingAs(User::factory()->create());
        $document = $this->upload();
        $document->update(['status' => 'ready', 'screening_state' => 'unverified']);
        $route = '/api/documents/'.$document->id;
        $this->getJson($route.'/download')->assertConflict();
        $this->postJson($route.'/preview')->assertNotFound();
        $this->postJson($route.'/retry')->assertAccepted();
        $this->fakeScreening(['*/documents' => Http::sequence()
            ->push([], 503, ['X-Index-Error' => 'scanner_unavailable'])
            ->push(['chunks' => 1], 200, ['X-Document-Screening' => $this->receipt($document)])
            ->push(['chunks' => 1], 200, ['X-Document-Screening' => $this->receipt($document, ['generation' => 3])])], generation: 3);
        $this->index($document->fresh(), fails: true);
        $this->getJson($route)->assertJsonPath('screening_state', 'scanner_failed');
        $this->getJson($route.'/download')->assertConflict();
        $this->postJson($route.'/retry')->assertAccepted();
        $this->index($document->fresh(), fails: true);
        $this->getJson($route.'/download')->assertConflict();
        $this->postJson($route.'/retry')->assertAccepted();
        $this->index($document->fresh());
        $this->getJson($route.'/download')->assertOk();
    }

    public function test_migration_rollback_and_reapplication_never_infer_a_clean_verdict(): void
    {
        Sanctum::actingAs(User::factory()->create());
        $document = $this->upload();
        $migration = require database_path('migrations/2026_12_22_120000_add_document_screening_verdicts.php');
        $migration->down();
        try {
            $this->assertFalse(Schema::hasColumn('documents', 'screening_state'));
            $this->assertDatabaseHas('documents', ['id' => $document->id, 'sha256' => $document->sha256]);
        } finally {
            $migration->up();
        }
        $this->assertDatabaseHas('documents', ['id' => $document->id, 'screening_state' => 'unverified', 'screened_sha256' => null]);
        $this->getJson('/api/documents/'.$document->id.'/download')->assertConflict();
    }

    public function test_late_clean_result_cannot_restore_a_deleted_upload(): void
    {
        Sanctum::actingAs(User::factory()->create());
        $document = $this->upload();
        $route = '/api/documents/'.$document->id;
        $this->fakeScreening(['*/documents' => function () use ($document, $route) {
            $this->postJson($route.'/retry')->assertConflict();
            $this->deleteJson($route)->assertNoContent();

            return Http::response(['chunks' => 1], 200, ['X-Document-Screening' => $this->receipt($document)]);
        }, '*/documents/*' => Http::response([], 204)]);

        $this->index($document);
        $this->assertDatabaseMissing('documents', ['id' => $document->id]);
        $this->getJson($route.'/download')->assertNotFound();
        Storage::disk('local')->assertMissing($document->path);
    }

    public function test_strict_history_hides_legacy_personal_threads_without_source_tracking(): void
    {
        $owner = User::factory()->create();
        Sanctum::actingAs($owner);
        $legacy = Conversation::create(['user_id' => $owner->id, 'title' => 'Legacy synthetic conversation']);
        $tracked = Conversation::create(['user_id' => $owner->id, 'title' => 'Tracked synthetic conversation', 'tracks_access' => true]);

        $this->getJson('/api/conversations/'.$legacy->id)->assertNotFound();
        $this->getJson('/api/conversations/'.$tracked->id)->assertOk();
    }
}
