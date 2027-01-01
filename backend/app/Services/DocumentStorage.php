<?php

namespace App\Services;

use App\Models\Document;
use Aws\Exception\AwsException;
use Illuminate\Filesystem\AwsS3V3Adapter;
use Illuminate\Filesystem\FilesystemAdapter;
use Illuminate\Http\UploadedFile;
use Illuminate\Support\Facades\Storage;
use Illuminate\Support\Str;
use League\Flysystem\FilesystemException;
use Throwable;

class DocumentStorage
{
    public function configuredDisk(): string
    {
        return (string) config('filesystems.documents');
    }

    public function diskFor(Document $document): string
    {
        return $document->storage_disk ?? 'local';
    }

    public function exists(Document $document): bool
    {
        return $this->perform($this->diskFor($document), fn (FilesystemAdapter $disk): bool => $disk->fileExists($document->path));
    }

    public function store(UploadedFile $file, string $owner, string $disk): string
    {
        $stream = fopen($file->getPathname(), 'rb');
        if ($stream === false) {
            throw new DocumentStorageException('storage_unavailable');
        }
        try {
            return $this->storeStream($stream, $owner, $disk);
        } finally {
            fclose($stream);
        }
    }

    /** @param resource $stream */
    public function storeStream($stream, string $owner, string $disk): string
    {
        $path = 'documents/'.$owner.'/'.Str::uuid();
        $this->write($stream, $disk, $path);

        return $path;
    }

    public function copy(Document $document, string $target): void
    {
        $object = $document->replicate()->forceFill(['storage_disk' => $target]);
        $digest = $this->digest($document);
        $object->sha256 = $digest;
        if (! $this->exists($object)) {
            $stream = $this->verifiedRead($document);
            try {
                $this->write($stream, $target, $document->path);
            } finally {
                fclose($stream);
            }
        }
        $this->digest($object);
    }

    /** @param resource $stream */
    private function write($stream, string $disk, string $path): void
    {
        $stored = $this->perform($disk, function (FilesystemAdapter $storage) use ($path, $stream): bool {
            if ($storage instanceof AwsS3V3Adapter) {
                // Bucket policy owns privacy. R2 does not accept object ACL headers.
                $storage->getClient()->putObject(['Bucket' => config('filesystems.disks.s3.bucket'),
                    'Key' => $path, 'Body' => $stream, 'ContentType' => 'application/octet-stream']);

                return true;
            }

            return $storage->put($path, $stream);
        });
        if (! $stored) {
            throw new DocumentStorageException('storage_unavailable');
        }
    }

    /** @return resource */
    public function read(Document $document)
    {
        if (! $this->exists($document)) {
            throw new DocumentStorageException('original_missing');
        }
        $stream = $this->perform($this->diskFor($document), fn (FilesystemAdapter $disk) => $disk->readStream($document->path));
        if (! is_resource($stream)) {
            throw new DocumentStorageException('storage_unavailable');
        }

        return $stream;
    }

    /** @return resource */
    public function verifiedRead(Document $document)
    {
        $source = $this->read($document);
        $copy = fopen('php://temp/maxmemory:2097152', 'w+b');
        if ($copy === false) {
            fclose($source);
            throw new DocumentStorageException('storage_unavailable');
        }
        try {
            $bytes = stream_copy_to_stream($source, $copy, 10 * 1024 * 1024 + 1);
            if ($bytes === false || $bytes > 10 * 1024 * 1024) {
                throw new DocumentStorageException('integrity_mismatch');
            }
            rewind($copy);
            if ($document->sha256 !== null) {
                $hash = hash_init('sha256');
                hash_update_stream($hash, $copy);
                if (! hash_equals($document->sha256, hash_final($hash))) {
                    throw new DocumentStorageException('integrity_mismatch');
                }
                rewind($copy);
            }

            return $copy;
        } catch (Throwable $error) {
            fclose($copy);
            throw $error;
        } finally {
            fclose($source);
        }
    }

    public function digest(Document $document): string
    {
        $stream = $this->verifiedRead($document);
        try {
            $hash = hash_init('sha256');
            hash_update_stream($hash, $stream);

            return hash_final($hash);
        } finally {
            fclose($stream);
        }
    }

    public function delete(string $disk, string $path): void
    {
        if (! $this->perform($disk, fn (FilesystemAdapter $storage): bool => $storage->delete($path))) {
            throw new DocumentStorageException('storage_unavailable');
        }
    }

    public function ready(): bool
    {
        return $this->perform($this->configuredDisk(), function (FilesystemAdapter $disk): bool {
            if ($disk instanceof AwsS3V3Adapter) {
                $disk->getClient()->headBucket(['Bucket' => config('filesystems.disks.s3.bucket')]);

                return true;
            }

            if (! is_dir($disk->path(''))) {
                $disk->makeDirectory('documents');
            }

            return is_writable($disk->path(''));
        });
    }

    private function perform(string $name, callable $operation): mixed
    {
        if (! in_array($name, ['local', 's3'], true)) {
            throw new DocumentStorageException('storage_unavailable');
        }
        try {
            $disk = Storage::disk($name);
            if ($disk instanceof AwsS3V3Adapter
                && (! config('filesystems.disks.s3.key') || ! config('filesystems.disks.s3.secret') || ! config('filesystems.disks.s3.bucket'))) {
                throw new DocumentStorageException('storage_unavailable');
            }

            return $operation($disk);
        } catch (FilesystemException|AwsException|\InvalidArgumentException $error) {
            for ($cause = $error; $cause !== null; $cause = $cause->getPrevious()) {
                if ($cause instanceof AwsException && (in_array($cause->getStatusCode(), [401, 403], true)
                    || in_array($cause->getAwsErrorCode(), ['AccessDenied', 'InvalidAccessKeyId', 'SignatureDoesNotMatch'], true))) {
                    throw new DocumentStorageException('storage_permission');
                }
            }
            throw new DocumentStorageException('storage_unavailable');
        }
    }
}
