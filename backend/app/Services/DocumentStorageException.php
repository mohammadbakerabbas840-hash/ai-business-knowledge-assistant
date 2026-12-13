<?php

namespace App\Services;

use Symfony\Component\HttpKernel\Exception\HttpException;

class DocumentStorageException extends HttpException
{
    public function __construct(public readonly string $reason)
    {
        parent::__construct($reason === 'original_missing' ? 409 : 503, match ($reason) {
            'original_missing' => 'The original document is unavailable. Re-upload the same file to recover it.',
            'storage_permission' => 'Private document storage denied access. Contact an administrator.',
            'integrity_mismatch' => 'The stored document failed the integrity check. Contact an administrator.',
            default => 'Private document storage is temporarily unavailable. Try again.',
        });
    }
}
