<?php

namespace Tests\Feature;

use App\Models\User;
use Closure;
use Illuminate\Database\ConnectionInterface;
use Illuminate\Foundation\Testing\RefreshDatabase;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\File;
use Illuminate\Support\Str;
use PHPUnit\Framework\Attributes\DataProvider;
use Symfony\Component\Process\Process;
use Tests\TestCase;

class WorkspaceAuthorizationConcurrencyTest extends TestCase
{
    use RefreshDatabase;

    public function test_indexing_claim_is_unique_and_a_late_worker_cannot_publish_a_newer_revision(): void
    {
        $config = DB::connection()->getConfig();
        if (getenv('RUN_PG_NOTIFICATION_BARRIER') !== '1' || $config['driver'] !== 'pgsql') {
            $this->markTestSkipped('Requires an explicitly enabled disposable PostgreSQL database.');
        }
        $this->assertSame('127.0.0.1', $config['host']);
        config(['database.connections.indexing_barrier' => $config]);
        $writer = DB::connection('indexing_barrier');
        $account = User::factory()->make();
        $account->setConnection('indexing_barrier');
        $account->save();
        $document = $writer->table('documents')->insertGetId(['user_id' => $account->id,
            'name' => 'policy.txt', 'path' => 'synthetic', 'status' => 'pending']);
        $storage = storage_path('framework/testing/index-race-'.Str::uuid());
        mkdir($storage.'/app/private', 0700, true);
        file_put_contents($storage.'/app/private/synthetic', 'Synthetic policy');
        $release = $storage.'/release';
        $php = PHP_OS_FAMILY === 'Windows' ? [PHP_BINARY, '-d', 'extension=pdo_pgsql'] : [PHP_BINARY];
        $command = [...$php, base_path('tests/Support/postgres-race-request.php')];
        $env = ['APP_ENV' => 'testing', 'LARAVEL_STORAGE_PATH' => $storage, 'LOG_CHANNEL' => 'stderr'];
        $start = fn (array $input) => new Process($command, base_path(), $env, json_encode($input, JSON_THROW_ON_ERROR), 12);
        $worker = $start(['index_document' => $document, 'release_file' => $release]);
        try {
            $worker->start();
            $claimed = $worker->waitUntil(fn (string $type, string $output) => str_contains($output, 'INDEX_CLAIMED'));
            $this->assertTrue($claimed, $worker->getOutput().$worker->getErrorOutput());
            $this->assertSame('processing', $writer->table('documents')->where('id', $document)->value('status'));
            $duplicate = $start(['index_document' => $document]);
            $this->assertSame(0, $duplicate->run());
            $this->assertStringContainsString('INDEX_RESULT:skipped', $duplicate->getOutput());

            $writer->table('documents')->where('id', $document)->update(['index_generation' => 1, 'status' => 'pending']);
            file_put_contents($release, 'continue');
            $this->assertSame(0, $worker->wait());
            $this->assertStringContainsString('INDEX_RESULT:sent', $worker->getOutput());
            $current = $writer->table('documents')->where('id', $document)->first();
            $this->assertSame('pending', $current->status);
            $this->assertSame(1, $current->index_generation);
            $this->assertSame(0, $current->chunks);
        } finally {
            $worker->stop();
            $writer->table('documents')->where('id', $document)->delete();
            $account->delete();
            DB::purge('indexing_barrier');
            File::deleteDirectory($storage);
        }
    }

    public static function overlaps(): array
    {
        return [
            'share revocation before snapshot read' => ['share', 404],
            'membership removal before inbox read' => ['membership', 404],
            'reviewer removal before decision' => ['assignment', 404],
            'competing reviewer decision with old revision' => ['decision', 409],
            'review already completed by a competing request' => ['completion', 409],
            'document grant removed before replying' => ['reply', 404],
            'document grant removed before posting a mention' => ['mention', 404],
            'document grant removed before returning metadata search' => ['search', 200],
            'document grant removed before delivering CSV result' => ['export_csv', 404],
            'document grant removed before delivering XLSX' => ['export_xlsx', 404],
            'document grant removed before delivering PDF' => ['export_pdf', 404],
            'document grant removed after authorized passage retrieval' => ['retrieval_revoke', 409],
            'document deleted after authorized passage retrieval' => ['retrieval_delete', 409],
        ];
    }

    #[DataProvider('overlaps')]
    public function test_request_observes_the_state_committed_by_the_transaction_it_waited_for(string $scenario, int $status): void
    {
        $config = DB::connection()->getConfig();
        if (getenv('RUN_PG_NOTIFICATION_BARRIER') !== '1' || $config['driver'] !== 'pgsql') {
            $this->markTestSkipped('Requires an explicitly enabled disposable PostgreSQL database.');
        }
        $this->assertSame('127.0.0.1', $config['host']);
        config(['database.connections.authorization_barrier' => $config]);
        $writer = DB::connection('authorization_barrier');
        $organization = (string) Str::uuid();
        $users = [];
        $process = null;
        $storage = null;
        try {
            foreach (['owner', 'member'] as $role) {
                $account = User::factory()->make(['email' => "$role-$organization@example.test"]);
                $account->setConnection('authorization_barrier');
                $account->save();
                $users[$role] = $account;
            }
            $writer->table('organizations')->insert(['id' => $organization, 'name' => 'Synthetic workspace']);
            foreach ($users as $role => $account) {
                $writer->table('organization_members')->insert(['organization_id' => $organization, 'user_id' => $account->id, 'role' => $role]);
            }

            $token = $users[$scenario === 'completion' ? 'owner' : 'member']->createToken('synthetic-barrier')->plainTextToken;
            $export = str_starts_with($scenario, 'export_');
            $retrieval = str_starts_with($scenario, 'retrieval_');
            if ($export) {
                $storage = storage_path('framework/testing/export-race-'.$organization);
                mkdir($storage.'/app/private', 0700, true);
                file_put_contents($storage.'/app/private/synthetic', "Revenue\n425\n");
            }
            [$path, $method, $body, $mutate] = $this->scenario($writer, $scenario, $organization, $users['owner']->id, $users['member']->id);
            $writer->beginTransaction();
            $writer->table('organizations')->where('id', $organization)->lockForUpdate()->first();
            $writerPid = (int) $writer->scalar('select pg_backend_pid()');
            $mutate();

            $php = PHP_OS_FAMILY === 'Windows' ? [PHP_BINARY, '-d', 'extension=pdo_pgsql'] : [PHP_BINARY];
            $command = [...$php, base_path('tests/Support/postgres-race-request.php')];
            $environment = ['APP_ENV' => 'testing', 'CACHE_STORE' => 'array'];
            if ($storage !== null) {
                $environment['LARAVEL_STORAGE_PATH'] = $storage;
            }
            $process = new Process($command, base_path(), $environment, json_encode([
                'path' => $path, 'method' => $method, 'body' => $body, 'organization' => $organization, 'token' => $token,
                'fake_spreadsheet' => $export,
                'fake_search' => $retrieval,
            ], JSON_THROW_ON_ERROR), 15);
            $process->start();
            $deadline = hrtime(true) + 6_000_000_000;
            $blocked = false;
            do {
                if (preg_match('/PID:(\d+)/', $process->getOutput(), $match)) {
                    $blocked = (bool) $writer->scalar('select ? = any (pg_blocking_pids(?))', [$writerPid, (int) $match[1]]);
                }
                if (! $blocked) {
                    usleep(10_000);
                }
            } while (! $blocked && $process->isRunning() && hrtime(true) < $deadline);
            $this->assertTrue($blocked, 'The actual API request must be waiting on the writer before commit.');
            if ($export) {
                $this->assertStringContainsString('ANALYSIS_FINISHED', $process->getOutput());
            }
            if ($retrieval) {
                $this->assertStringContainsString('RETRIEVAL_FINISHED', $process->getOutput());
            }
            $writer->commit();
            $this->assertSame(0, $process->wait(), 'The isolated request worker failed.');
            $this->assertSame(1, preg_match('/^RESULT:(.+)$/m', $process->getOutput(), $result));
            $response = json_decode($result[1], true, flags: JSON_THROW_ON_ERROR);
            $this->assertSame($status, $response['status']);
            $this->assertStringNotContainsString('Confidential synthetic content', $response['body']);
            if ($scenario === 'decision') {
                $this->assertSame('approved', $writer->table('workspace_reviews')->where('organization_id', $organization)->value('state'));
            }
            if ($scenario === 'completion') {
                $this->assertSame('completed', $writer->table('workspace_reviews')->where('organization_id', $organization)->value('state'));
            }
            if ($scenario === 'search') {
                $this->assertSame([], json_decode($response['body'], true, flags: JSON_THROW_ON_ERROR)['documents']);
            }
            if (in_array($scenario, ['reply', 'mention'], true)) {
                $this->assertSame(1, $writer->table('document_comments')->whereIn('document_id',
                    $writer->table('documents')->where('organization_id', $organization)->select('id'))->count());
            }
        } finally {
            if ($writer->transactionLevel() > 0) {
                $writer->rollBack();
            }
            $process?->stop();
            $writer->table('conversations')->where('organization_id', $organization)->delete();
            $writer->table('documents')->where('organization_id', $organization)->delete();
            $writer->table('organizations')->where('id', $organization)->delete();
            foreach ($users as $account) {
                $account->tokens()->delete();
                $account->delete();
            }
            DB::purge('authorization_barrier');
            if ($storage !== null) {
                File::deleteDirectory($storage);
            }
        }
    }

    /** @return array{string, string, array, Closure} */
    private function scenario(ConnectionInterface $writer, string $scenario, string $organization, int $owner, int $member): array
    {
        if ($scenario === 'membership') {
            $writer->table('review_notifications')->insert(['organization_id' => $organization, 'user_id' => $member,
                'created_at' => now(), 'activity_action' => 'member_added', 'activity_key' => 'membership:'.Str::uuid()]);

            return ['/api/review-notifications', 'GET', [], fn () => $writer->table('organization_members')
                ->where('organization_id', $organization)->where('user_id', $member)->delete()];
        }
        if ($scenario === 'share') {
            $thread = $writer->table('conversations')->insertGetId(['organization_id' => $organization, 'user_id' => $owner,
                'title' => 'Confidential synthetic content', 'tracks_access' => true]);
            $message = $writer->table('messages')->insertGetId(['conversation_id' => $thread, 'role' => 'user',
                'content' => 'Confidential synthetic content']);
            $writer->table('conversation_shares')->insert(['conversation_id' => $thread, 'user_id' => $member,
                'through_message_id' => $message, 'title' => 'Confidential synthetic content', 'created_at' => now()]);

            return ["/api/shared-conversations/$thread", 'GET', [], fn () => $writer->table('conversation_shares')
                ->where('conversation_id', $thread)->where('user_id', $member)->delete()];
        }

        $export = str_starts_with($scenario, 'export_');
        $document = $writer->table('documents')->insertGetId(['organization_id' => $organization, 'user_id' => $owner,
            'name' => $export ? 'synthetic.csv' : 'Confidential synthetic content', 'path' => 'synthetic', 'status' => 'ready']);
        if ($export) {
            $writer->table('documents')->where('id', $document)->update(['restricted' => true]);
            $grant = ['document_id' => $document, 'user_id' => $member];
            $writer->table('document_access_grants')->insert($grant);
            $body = ['question' => 'Total Revenue'];
            if ($scenario !== 'export_csv') {
                $body['export'] = substr($scenario, 7);
            }

            return ["/api/documents/$document/spreadsheet-analysis", 'POST', $body,
                fn () => $writer->table('document_access_grants')->where($grant)->delete()];
        }
        if (str_starts_with($scenario, 'retrieval_')) {
            $writer->table('documents')->where('id', $document)->update(['restricted' => true]);
            $grant = ['document_id' => $document, 'user_id' => $member];
            $writer->table('document_access_grants')->insert($grant);
            $mutation = $scenario === 'retrieval_delete'
                ? fn () => $writer->table('documents')->where('id', $document)->delete()
                : fn () => $writer->table('document_access_grants')->where($grant)->delete();

            return ['/api/search', 'POST', ['query' => 'Confidential synthetic content', 'mode' => 'keyword'], $mutation];
        }
        if (in_array($scenario, ['reply', 'mention', 'search'], true)) {
            $writer->table('documents')->where('id', $document)->update(['restricted' => true]);
            $grant = ['document_id' => $document, 'user_id' => $member];
            $writer->table('document_access_grants')->insert($grant);
            $root = $writer->table('document_comments')->insertGetId(['document_id' => $document, 'author_id' => $owner, 'body' => 'Synthetic thread']);
            $mutation = fn () => $writer->table('document_access_grants')->where($grant)->delete();
            if ($scenario === 'search') {
                return ['/api/search', 'POST', ['query' => 'Confidential synthetic content'], $mutation];
            }
            $body = ['body' => 'Synthetic contribution'] + ($scenario === 'reply' ? ['parent_id' => $root] : ['mentions' => [$owner]]);

            return ["/api/documents/$document/comments", 'POST', $body, $mutation];
        }
        $review = $writer->table('workspace_reviews')->insertGetId(['organization_id' => $organization, 'requester_id' => $owner,
            'document_id' => $document, 'subject_revision' => 0, 'state' => $scenario === 'completion' ? 'approved' : 'pending', 'revision' => 1]);
        $assignment = $writer->table('workspace_reviewers')->where('workspace_review_id', $review)->where('user_id', $member);
        $writer->table('workspace_reviewers')->insert(['workspace_review_id' => $review, 'user_id' => $member,
            'state' => $scenario === 'completion' ? 'approved' : 'pending']);
        if ($scenario === 'completion') {
            return ["/api/reviews/$review/decisions", 'POST', ['revision' => 1, 'action' => 'completed'],
                fn () => $writer->table('workspace_reviews')->where('id', $review)->update(['state' => 'completed', 'revision' => 2])];
        }
        $mutation = $scenario === 'assignment'
            ? fn () => $assignment->delete()
            : function () use ($writer, $assignment, $review) {
                $assignment->update(['state' => 'approved']);
                $writer->table('workspace_reviews')->where('id', $review)->update(['state' => 'approved', 'revision' => 2]);
            };

        return ["/api/reviews/$review/decisions", 'POST', ['revision' => 1, 'action' => 'rejected', 'explanation' => 'Synthetic decision'], $mutation];
    }
}
