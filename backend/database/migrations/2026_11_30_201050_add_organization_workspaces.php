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
        Schema::create('organizations', function (Blueprint $table) {
            $table->uuid('id')->primary();
            $table->string('name', 100);
            $table->timestamps();
        });
        Schema::create('organization_members', function (Blueprint $table) {
            $table->foreignUuid('organization_id')->constrained()->cascadeOnDelete();
            $table->foreignId('user_id')->constrained()->cascadeOnDelete();
            $table->string('role', 16);
            $table->primary(['organization_id', 'user_id']);
            $table->index('user_id');
        });
        Schema::table('documents', function (Blueprint $table) {
            $table->dropUnique(['user_id', 'sha256']);
            $table->foreignUuid('organization_id')->nullable()->constrained()->restrictOnDelete();
            $table->unique(['organization_id', 'sha256']);
            $table->index(['organization_id', 'id']);
        });
        DB::statement('CREATE UNIQUE INDEX documents_personal_hash ON documents (user_id, sha256) WHERE organization_id IS NULL');
        Schema::table('conversations', function (Blueprint $table) {
            $table->foreignUuid('organization_id')->nullable()->constrained()->restrictOnDelete();
            $table->index(['user_id', 'organization_id', 'updated_at', 'id'], 'conversations_workspace_history');
        });
    }

    /**
     * Reverse the migrations.
     */
    public function down(): void
    {
        if (DB::table('organizations')->exists()) {
            throw new RuntimeException('Archive organization data before rolling back workspaces.');
        }
        Schema::table('conversations', function (Blueprint $table) {
            $table->dropIndex('conversations_workspace_history');
            $table->dropConstrainedForeignId('organization_id');
        });
        DB::statement('DROP INDEX documents_personal_hash');
        Schema::table('documents', function (Blueprint $table) {
            $table->dropUnique(['organization_id', 'sha256']);
            $table->dropIndex(['organization_id', 'id']);
            $table->dropConstrainedForeignId('organization_id');
            $table->unique(['user_id', 'sha256']);
        });
        Schema::dropIfExists('organization_members');
        Schema::dropIfExists('organizations');
    }
};
