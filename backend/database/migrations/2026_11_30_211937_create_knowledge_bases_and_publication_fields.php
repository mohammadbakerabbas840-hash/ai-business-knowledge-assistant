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
        Schema::create('knowledge_bases', function (Blueprint $table) {
            $table->id();
            $table->foreignId('user_id')->constrained()->restrictOnDelete();
            $table->foreignUuid('organization_id')->nullable()->constrained()->restrictOnDelete();
            $table->string('name', 100);
            $table->string('department', 100)->nullable();
            $table->boolean('requires_approval')->default(false);
            $table->timestamps();
            $table->index(['organization_id', 'user_id']);
        });
        // SQLite rebuilds this table to add the foreign key and cannot preserve partial index predicates.
        DB::statement('DROP INDEX documents_personal_hash');
        Schema::table('documents', function (Blueprint $table) {
            $table->foreignId('knowledge_base_id')->nullable()->constrained()->restrictOnDelete();
            $table->string('folder', 100)->nullable();
            $table->json('tags')->nullable();
            $table->date('expires_on')->nullable();
            $table->string('publication_state', 16)->default('published');
        });
        $this->restorePersonalHashIndex();
        Schema::create('document_publication_events', function (Blueprint $table) {
            $table->id();
            $table->foreignId('document_id')->constrained()->cascadeOnDelete();
            $table->foreignId('user_id')->nullable()->constrained()->nullOnDelete();
            $table->string('event', 24);
            $table->timestamp('created_at');
        });
    }

    /**
     * Reverse the migrations.
     */
    public function down(): void
    {
        if (DB::table('knowledge_bases')->exists() || DB::table('documents')->whereNotNull('expires_on')->exists()) {
            throw new RuntimeException('Rollback would remove knowledge-base and publication controls.');
        }
        Schema::dropIfExists('document_publication_events');
        DB::statement('DROP INDEX documents_personal_hash');
        Schema::table('documents', function (Blueprint $table) {
            $table->dropConstrainedForeignId('knowledge_base_id');
            $table->dropColumn(['folder', 'tags', 'expires_on', 'publication_state']);
        });
        $this->restorePersonalHashIndex();
        Schema::dropIfExists('knowledge_bases');
    }

    private function restorePersonalHashIndex(): void
    {
        DB::statement('CREATE UNIQUE INDEX documents_personal_hash ON documents (user_id, sha256) WHERE organization_id IS NULL');
    }
};
