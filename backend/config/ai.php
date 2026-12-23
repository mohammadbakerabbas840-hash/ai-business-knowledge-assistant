<?php

return [
    'url' => env('AI_SERVICE_URL', 'http://127.0.0.1:8001'),
    'token' => env('AI_SERVICE_TOKEN', ''),
    'receipt_max_age' => (int) env('DOCUMENT_RECEIPT_MAX_AGE_SECONDS', 604800),
    'signature_max_age' => (int) env('DOCUMENT_SIGNATURE_MAX_AGE_SECONDS', 86400),
    'screening_mode' => env('DOCUMENT_SCREENING_MODE', 'required'),
    'synthetic_screening_allowed' => env('AI_MODE', 'local') === 'local'
        && in_array(env('APP_ENV'), ['local', 'testing'], true)
        && ! env('REQUIRE_MALWARE_SCAN') && ! env('RENDER') && ! env('RENDER_SERVICE_ID'),
    'conversation_retention_days' => (int) env('CONVERSATION_RETENTION_DAYS', 0),
    'daily_chat_limit' => (int) env('AI_DAILY_CHAT_LIMIT', 0),
    'generation_rates' => json_decode((string) env('AI_GENERATION_RATES', '{}'), true) ?? [],
    'qualification' => [
        'only' => env('AI_PROVIDER_QUALIFICATION_ONLY', false),
        'organization' => env('AI_PROVIDER_QUALIFICATION_ORG_ID'),
        'operator' => env('AI_PROVIDER_QUALIFICATION_OPERATOR_ID'),
        'document' => env('AI_PROVIDER_QUALIFICATION_DOCUMENT_ID'),
        'sha256' => env('AI_PROVIDER_QUALIFICATION_DOCUMENT_SHA256'),
        'models' => env('AI_PROVIDER_QUALIFICATION_MODELS'),
    ],
];
