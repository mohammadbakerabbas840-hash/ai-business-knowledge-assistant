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
        Schema::create('discussion_events', function (Blueprint $table) {
            $table->id();
            $table->foreignId('document_comment_id')->nullable()->constrained()->cascadeOnDelete();
            $table->foreignId('conversation_comment_id')->nullable()->constrained()->cascadeOnDelete();
            $table->string('action', 16);
            $table->timestamp('created_at');
            $table->index(['document_comment_id', 'id']);
            $table->index(['conversation_comment_id', 'id']);
        });
    }

    /**
     * Reverse the migrations.
     */
    public function down(): void
    {
        Schema::dropIfExists('discussion_events');
    }
};
