<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    /**
     * Run the migrations.
     */
    public function up(): void
    {
        Schema::table('documents', function (Blueprint $table) {
            $table->uuid('version_series')->nullable();
            $table->unsignedInteger('version_number')->default(1);
            $table->unsignedBigInteger('supersedes_id')->nullable();
            $table->timestamp('superseded_at')->nullable();
            $table->unique(['version_series', 'version_number']);
        });
    }

    /**
     * Reverse the migrations.
     */
    public function down(): void
    {
        if (DB::table('documents')->whereNotNull('version_series')->exists()) {
            throw new RuntimeException('A rollback would expose archived documents as current. Archive version data first.');
        }
        Schema::table('documents', function (Blueprint $table) {
            $table->dropUnique(['version_series', 'version_number']);
            $table->dropColumn(['version_series', 'version_number', 'supersedes_id', 'superseded_at']);
        });
    }
};
