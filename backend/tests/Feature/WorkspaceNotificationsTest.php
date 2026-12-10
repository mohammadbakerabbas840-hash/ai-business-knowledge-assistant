<?php

namespace Tests\Feature;

use App\Jobs\IndexDocument;
use App\Models\Conversation;
use App\Models\Document;
use App\Models\User;
use App\Services\AiService;
use App\Services\WorkspaceNotifications;
use Illuminate\Foundation\Testing\RefreshDatabase;
use Illuminate\Http\UploadedFile;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Facades\Queue;
use Illuminate\Support\Facades\Storage;
use Laravel\Sanctum\Sanctum;
use RuntimeException;
use Tests\TestCase;

class WorkspaceNotificationsTest extends TestCase
{
    use RefreshDatabase;

    private const INBOX = '/api/review-notifications';

    public function test_invitations_and_membership_notifications_are_private_and_follow_the_lifecycle(): void
    {
        [$owner, $org, $headers] = $this->workspace();
        $recipient = User::factory()->create();
        $outsider = User::factory()->create();
        $invite = "/api/organizations/$org/invitations";
        $members = "/api/organizations/$org/members";

        $first = $this->postJson($invite, ['user_id' => $recipient->id, 'role' => 'member'])->assertCreated()->json();
        $second = $this->postJson($invite, ['user_id' => $recipient->id, 'role' => 'member'])->assertCreated()->json();
        Sanctum::actingAs($outsider);
        $this->getJson(self::INBOX)->assertOk()->assertJsonPath('unread', 0);
        Sanctum::actingAs($recipient);
        $this->getJson(self::INBOX)->assertOk()->assertJsonPath('unread', 1)->assertJsonPath('data.0.action', 'invitation_received')
            ->assertDontSee($second['token'])->assertDontSee($org);
        $this->getJson(self::INBOX, $headers)->assertNotFound();
        $this->postJson('/api/workspace-invitations/accept', ['token' => $first['token']])->assertNotFound();
        $this->postJson('/api/workspace-invitations/accept', ['token' => $second['token']])->assertOk();
        $this->getJson(self::INBOX)->assertOk()->assertJsonPath('unread', 0);

        Sanctum::actingAs($owner);
        $this->assertSame(['invitation_accepted'], $this->actions($headers));
        $this->postJson($members, ['user_id' => $recipient->id, 'role' => 'manager'])->assertNoContent();
        $this->postJson($members, ['user_id' => $recipient->id, 'role' => 'manager'])->assertNoContent();
        Sanctum::actingAs($recipient);
        $this->assertSame(['member_role_changed'], $this->actions($headers));
        Sanctum::actingAs($owner);
        $this->deleteJson($members.'/'.$recipient->id)->assertNoContent();
        $this->deleteJson($members.'/'.$recipient->id)->assertNoContent();
        Sanctum::actingAs($recipient);
        $this->getJson(self::INBOX, $headers)->assertNotFound();
        $this->assertSame(['member_removed'], $this->actions([]));
    }

    public function test_shares_updates_and_document_grants_are_deduplicated_and_revocation_has_no_resource_link(): void
    {
        [$owner, $org, $headers] = $this->workspace();
        $member = $this->member($org);
        $thread = Conversation::create(['user_id' => $owner->id, 'organization_id' => $org, 'title' => 'Private synthetic topic', 'tracks_access' => true]);
        $thread->messages()->create(['role' => 'user', 'content' => 'Synthetic opening']);
        $share = "/api/conversations/{$thread->id}/shares/{$member->id}";
        $document = Document::create(['user_id' => $owner->id, 'organization_id' => $org, 'name' => 'Private document',
            'path' => 'synthetic', 'status' => 'ready', 'restricted' => true]);
        $access = "/api/documents/{$document->id}/access";
        $this->putJson($share, [], $headers)->assertNoContent();
        $this->putJson($share, [], $headers)->assertNoContent();
        $thread->messages()->create(['role' => 'user', 'content' => 'Synthetic later message']);
        $this->putJson($share, ['refresh' => true], $headers)->assertNoContent();
        $this->putJson($share, ['refresh' => true], $headers)->assertNoContent();
        $this->putJson($access, ['restricted' => true, 'user_ids' => [$member->id]], $headers)->assertNoContent();
        $this->putJson($access, ['restricted' => true, 'user_ids' => [$member->id]], $headers)->assertNoContent();

        Sanctum::actingAs($member);
        $this->assertSame(['document_access_granted', 'share_updated', 'share_granted', 'member_added'], $this->actions($headers));
        $this->getJson("/api/shared-conversations/{$thread->id}", $headers)->assertOk()->assertJsonCount(2, 'messages');

        Sanctum::actingAs($owner);
        $this->deleteJson($share, [], $headers)->assertNoContent();
        $this->deleteJson($share, [], $headers)->assertNoContent();
        $this->putJson($access, ['restricted' => true, 'user_ids' => []], $headers)->assertNoContent();
        Sanctum::actingAs($member);
        $this->assertSame(['document_access_revoked', 'share_revoked', 'member_added'], $this->actions($headers));
        $this->getJson(self::INBOX, $headers)->assertOk()->assertJsonPath('data.0.document_id', null)
            ->assertJsonPath('data.1.conversation_id', null)->assertDontSee('Private synthetic topic')->assertDontSee('Private document');
        $this->getJson("/api/shared-conversations/{$thread->id}", $headers)->assertNotFound();

        Sanctum::actingAs($owner);
        $thread->delete();
        $document->delete();
        Sanctum::actingAs($member);
        $this->assertSame(['member_added'], $this->actions($headers));
    }

    public function test_discussion_activity_targets_the_owner_or_parent_author_and_respects_preferences(): void
    {
        [$owner, $org, $headers] = $this->workspace();
        $member = $this->member($org);
        $thread = Conversation::create(['user_id' => $owner->id, 'organization_id' => $org, 'title' => 'Fixture', 'tracks_access' => true]);
        $thread->messages()->create(['role' => 'user', 'content' => 'Synthetic question']);
        $base = "/api/conversations/{$thread->id}";
        $this->putJson("$base/shares/{$member->id}", [], $headers)->assertNoContent();
        $document = Document::create(['user_id' => $owner->id, 'organization_id' => $org, 'name' => 'Fixture',
            'path' => 'fixture', 'status' => 'ready']);
        $discussion = "/api/documents/{$document->id}/comments";
        Sanctum::actingAs($member);
        $this->postJson("$base/comments", ['body' => 'Private conversation comment'], $headers)->assertCreated();
        $root = $this->postJson($discussion, ['body' => 'Private original comment'], $headers)->assertCreated()->json('id');
        $this->patchJson("$discussion/$root", ['body' => 'Private edited comment'], $headers)->assertNoContent();

        Sanctum::actingAs($owner);
        $this->assertSame(['discussion_edited', 'discussion_posted', 'discussion_posted'], $this->actions($headers));
        $this->getJson(self::INBOX, $headers)->assertOk()->assertDontSee('Private edited comment');
        $this->postJson($discussion, ['body' => 'Private reply', 'parent_id' => $root], $headers)->assertCreated();
        $this->patchJson("$discussion/$root", ['resolved' => true], $headers)->assertNoContent();
        $this->patchJson("$discussion/$root", ['resolved' => true], $headers)->assertNoContent();
        $this->patchJson("$discussion/$root", ['resolved' => false], $headers)->assertNoContent();

        Sanctum::actingAs($member);
        $expected = ['discussion_reopened', 'discussion_resolved', 'discussion_replied', 'share_granted', 'member_added'];
        $this->assertSame($expected, $this->actions($headers));
        $this->putJson(self::INBOX.'/preferences', ['activity_enabled' => false], $headers)->assertOk()->assertJsonPath('activity_enabled', false);
        Sanctum::actingAs($owner);
        $this->postJson($discussion, ['body' => 'Opted out', 'parent_id' => $root], $headers)->assertCreated();
        Sanctum::actingAs($member);
        $this->assertSame($expected, $this->actions($headers));
    }

    public function test_document_upload_indexing_failure_retry_and_versions_write_notifications_once(): void
    {
        [$owner, $org, $headers] = $this->workspace();
        Queue::fake();
        Storage::fake('local');
        Http::fake(['*/documents' => Http::sequence()->push([], 503)->push(['chunks' => 1])->push(['chunks' => 2])]);
        $upload = UploadedFile::fake()->createWithContent('policy.txt', 'Synthetic first version');
        $document = $this->postJson('/api/documents', ['file' => $upload], $headers)->assertAccepted()->json('id');
        $job = new IndexDocument($document);
        try {
            $job->handle(app(AiService::class));
            $this->fail('The indexing job should report the failed upstream request.');
        } catch (RuntimeException $error) {
            $this->assertSame('Document indexing failed.', $error->getMessage());
        }
        $job->failed(null);
        $this->assertSame(['document_index_failed', 'document_uploaded'], $this->actions($headers));

        $this->postJson("/api/documents/$document/retry", [], $headers)->assertAccepted();
        $retry = new IndexDocument($document, 1);
        $retry->handle(app(AiService::class));
        $retry->handle(app(AiService::class));
        $version = $this->postJson('/api/documents', ['file' => UploadedFile::fake()->createWithContent('revision.txt', 'Synthetic second version'),
            'supersedes_id' => $document], $headers)->assertAccepted()->json('id');
        (new IndexDocument($version))->handle(app(AiService::class));
        $this->assertSame(['document_version_indexed', 'document_uploaded', 'document_retry_completed',
            'document_index_failed', 'document_uploaded'], $this->actions($headers));
        Http::assertSentCount(3);

        DB::beginTransaction();
        try {
            app(WorkspaceNotifications::class)->record($org, $owner->id, 'member_added', 'rollback-fixture');
            $this->assertDatabaseHas('review_notifications', ['activity_key' => 'rollback-fixture']);
        } finally {
            DB::rollBack();
        }
        $this->assertDatabaseMissing('review_notifications', ['activity_key' => 'rollback-fixture']);
    }

    public function test_removing_a_conversation_owner_ends_the_share_and_delivers_a_neutral_notice(): void
    {
        [$owner, $org, $headers] = $this->workspace();
        $author = $this->member($org);
        $reader = $this->member($org);
        $thread = Conversation::create(['user_id' => $author->id, 'organization_id' => $org,
            'title' => 'Private removed member topic', 'tracks_access' => true]);
        $thread->messages()->create(['role' => 'user', 'content' => 'Synthetic question']);
        Sanctum::actingAs($author);
        $this->putJson("/api/conversations/{$thread->id}/shares/{$reader->id}", [], $headers)->assertNoContent();
        Sanctum::actingAs($owner);
        $this->deleteJson("/api/organizations/$org/members/{$author->id}")->assertNoContent();
        Sanctum::actingAs($reader);
        $this->assertSame(['share_revoked', 'member_added'], $this->actions($headers));
        $this->getJson(self::INBOX, $headers)->assertOk()->assertJsonPath('data.0.conversation_id', null)
            ->assertDontSee('Private removed member topic');
    }

    private function workspace(): array
    {
        $owner = User::factory()->create();
        Sanctum::actingAs($owner);
        $org = $this->postJson('/api/organizations', ['name' => 'Synthetic workspace'])->assertCreated()->json('id');

        return [$owner, $org, ['X-Organization-Id' => $org]];
    }

    private function member(string $org): User
    {
        $member = User::factory()->create();
        $this->postJson("/api/organizations/$org/members", ['user_id' => $member->id, 'role' => 'member'])->assertNoContent();

        return $member;
    }

    private function actions(array $headers): array
    {
        return array_column($this->getJson(self::INBOX, $headers)->assertOk()->json('data'), 'action');
    }
}
