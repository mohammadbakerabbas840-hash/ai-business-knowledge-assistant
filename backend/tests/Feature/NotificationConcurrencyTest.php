<?php

namespace Tests\Feature;

use App\Services\WorkspaceNotifications;
use Illuminate\Foundation\Testing\RefreshDatabase;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Hash;
use Illuminate\Support\Str;
use Tests\TestCase;

class NotificationConcurrencyTest extends TestCase
{
    use RefreshDatabase;

    public function test_duplicate_notification_delivery_waits_for_the_first_commit(): void
    {
        $default = DB::getDefaultConnection();
        $config = DB::connection()->getConfig();
        if (getenv('RUN_PG_NOTIFICATION_BARRIER') !== '1' || $config['driver'] !== 'pgsql' || ! extension_loaded('pgsql')) {
            $this->markTestSkipped('Requires an explicitly enabled disposable PostgreSQL database and the PHP pgsql extension.');
        }
        $this->assertSame('127.0.0.1', $config['host'], 'The concurrency test is restricted to a disposable loopback database.');
        $parts = ['host' => $config['host'], 'port' => $config['port'], 'dbname' => $config['database'],
            'user' => $config['username'], 'password' => $config['password']];
        $options = [];
        foreach ($parts as $key => $value) {
            $options[] = $key."='".str_replace(['\\', "'"], ['\\\\', "\\'"], (string) $value)."'";
        }
        $contender = @pg_connect(implode(' ', $options), PGSQL_CONNECT_FORCE_NEW);
        $this->assertNotFalse($contender, 'Cannot connect to the isolated PostgreSQL contender session.');
        config(['database.connections.notification_barrier' => $config]);
        $writer = DB::connection('notification_barrier');
        $organization = (string) Str::uuid();
        $user = null;
        $key = 'barrier:'.$organization;

        try {
            $user = $writer->table('users')->insertGetId(['name' => 'Notification barrier fixture',
                'email' => $organization.'@example.test', 'password' => Hash::make(Str::random(64))]);
            $writer->table('organizations')->insert(['id' => $organization, 'name' => 'Notification barrier fixture']);
            $writer->table('organization_members')->insert(['organization_id' => $organization, 'user_id' => $user, 'role' => 'member']);

            $this->assertNotFalse(pg_query($contender, 'SET statement_timeout = 8000'));
            $writer->beginTransaction();
            $writerPid = (int) $writer->scalar('select pg_backend_pid()');
            DB::setDefaultConnection('notification_barrier');
            app(WorkspaceNotifications::class)->record($organization, $user, 'member_added', $key);
            DB::setDefaultConnection($default);

            $this->assertTrue(pg_send_query_params($contender, '
                insert into review_notifications (organization_id, user_id, activity_action, activity_key, created_at)
                values ($1, $2, $3, $4, current_timestamp)
                on conflict (organization_id, user_id, activity_key) do update set activity_key = excluded.activity_key
            ', [$organization, $user, 'member_added', $key]));
            $contenderPid = pg_get_pid($contender);
            $deadline = hrtime(true) + 5_000_000_000;
            do {
                $waiting = (bool) $writer->scalar('select ? = any (pg_blocking_pids(?))', [$writerPid, $contenderPid]);
                if (! $waiting) {
                    usleep(10_000);
                }
            } while (! $waiting && hrtime(true) < $deadline);
            $this->assertTrue($waiting, 'The contender must be waiting on the open business transaction before it commits.');

            $writer->commit();
            $result = pg_get_result($contender);
            $this->assertNotFalse($result);
            $this->assertSame(PGSQL_COMMAND_OK, pg_result_status($result));
            $this->assertSame(1, $writer->table('review_notifications')->where('activity_key', $key)->count());
        } finally {
            DB::setDefaultConnection($default);
            if ($writer->transactionLevel() > 0) {
                $writer->rollBack();
            }
            pg_close($contender);
            $writer->table('organizations')->where('id', $organization)->delete();
            if ($user !== null) {
                $writer->table('users')->where('id', $user)->delete();
            }
            DB::purge('notification_barrier');
        }
    }
}
