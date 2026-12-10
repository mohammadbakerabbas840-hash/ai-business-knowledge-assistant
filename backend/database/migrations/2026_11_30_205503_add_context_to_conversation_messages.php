<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    /**
     * Run the migrations.
     */
    public function up(): void
    {
        Schema::table('conversation_messages', function (Blueprint $table) {
            Schema::table('messages', function (Blueprint $table) {
                $table->json('context_document_ids')->nullable();
            });
            Schema::table('conversations', fn (Blueprint $table) => $table->index(['updated_at', 'id'], 'conversations_retention_index'));
        });
    }

    /**
     * Reverse the migrations.
     */
    public function down(): void
    {
        Schema::table('conversation_messages', function (Blueprint $table) {
            Schema::table('messages', fn (Blueprint $table) => $table->dropColumn('context_document_ids'));
            Schema::table('conversations', fn (Blueprint $table) => $table->dropIndex('conversations_retention_index'));
        });
    }
};
