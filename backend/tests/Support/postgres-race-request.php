<?php

use App\Jobs\IndexDocument;
use App\Services\AiService;
use Illuminate\Contracts\Http\Kernel;
use Illuminate\Http\Client\Request as UpstreamRequest;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;

if (getenv('RUN_PG_NOTIFICATION_BARRIER') !== '1' || getenv('DB_HOST') !== '127.0.0.1') {
    exit(2);
}

require __DIR__.'/../../vendor/autoload.php';
$app = require __DIR__.'/../../bootstrap/app.php';
$kernel = $app->make(Kernel::class);
$kernel->bootstrap();
$input = json_decode(stream_get_contents(STDIN), true, flags: JSON_THROW_ON_ERROR);
if (isset($input['index_document'])) {
    $app->instance('request', Request::create('/'));
    $called = false;
    Http::preventStrayRequests();
    Http::fake(['*/documents' => function () use (&$called, $input) {
        $called = true;
        echo 'INDEX_CLAIMED'.PHP_EOL;
        flush();
        $trigger = $input['release_file'] ?? null;
        if ($trigger === null) {
            throw new RuntimeException('A duplicate job must not call the index service.');
        }
        $deadline = hrtime(true) + 8_000_000_000;
        while (! is_file($trigger) && hrtime(true) < $deadline) {
            usleep(10_000);
        }
        if (! is_file($trigger)) {
            throw new RuntimeException('The index barrier was not released.');
        }

        return Http::response(['chunks' => 1]);
    }]);
    (new IndexDocument($input['index_document']))->handle($app->make(AiService::class));
    echo 'INDEX_RESULT:'.($called ? 'sent' : 'skipped').PHP_EOL;
    exit(0);
}
if (($input['fake_spreadsheet'] ?? false) === true) {
    Http::fake(['*/spreadsheet-analysis' => function () {
        echo 'ANALYSIS_FINISHED'.PHP_EOL;
        flush();

        return Http::response(['sheet' => 'CSV', 'columns' => [], 'rows' => [],
            'analysis' => ['results' => [['value' => 'Confidential synthetic content']]],
            'xlsx_base64' => base64_encode('Confidential synthetic content'),
            'pdf_base64' => base64_encode('%PDF-1.7 Confidential synthetic content')]);
    }]);
}
if (($input['fake_search'] ?? false) === true) {
    Http::fake(['*/search/passages' => function (UpstreamRequest $request) {
        echo 'RETRIEVAL_FINISHED'.PHP_EOL;
        flush();

        return Http::response(['has_more' => false, 'passages' => [
            ['document_id' => $request['document_ids'][0], 'position' => 0, 'location' => 'fixture',
                'text' => 'Confidential synthetic content'],
        ]]);
    }]);
}
DB::statement('set statement_timeout = 8000');
echo 'PID:'.DB::scalar('select pg_backend_pid()').PHP_EOL;
flush();
$request = Request::create($input['path'], $input['method'], server: [
    'HTTP_X_ORGANIZATION_ID' => $input['organization'],
    'HTTP_AUTHORIZATION' => 'Bearer '.$input['token'],
    'HTTP_ACCEPT' => 'application/json',
    'CONTENT_TYPE' => 'application/json',
], content: json_encode($input['body'], JSON_THROW_ON_ERROR));
$response = $kernel->handle($request);
echo 'RESULT:'.json_encode(['status' => $response->getStatusCode(), 'body' => $response->getContent()], JSON_THROW_ON_ERROR).PHP_EOL;
$kernel->terminate($request, $response);
