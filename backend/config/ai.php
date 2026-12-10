<?php

return [
    'url' => env('AI_SERVICE_URL', 'http://127.0.0.1:8001'),
    'token' => env('AI_SERVICE_TOKEN', ''),
    'conversation_retention_days' => (int) env('CONVERSATION_RETENTION_DAYS', 0),
    'daily_chat_limit' => (int) env('AI_DAILY_CHAT_LIMIT', 0),
    'generation_rates' => json_decode((string) env('AI_GENERATION_RATES', '{}'), true) ?? [],
];
