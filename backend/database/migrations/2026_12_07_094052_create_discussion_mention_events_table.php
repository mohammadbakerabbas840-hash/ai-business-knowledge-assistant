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
        Schema::create('discussion_mention_events', function (Blueprint $table) {
            $table->id();
            $table->foreignId('document_comment_id')->nullable()->constrained()->cascadeOnDelete();
            $table->foreignId('conversation_comment_id')->nullable()->constrained()->cascadeOnDelete();
            $table->foreignId('recipient_id')->constrained('users')->cascadeOnDelete();
            $table->timestamp('created_at');
            $table->unique(['document_comment_id', 'recipient_id']);
            $table->unique(['conversation_comment_id', 'recipient_id']);
        });
    }

    /**
     * Reverse the migrations.
     */
    public function down(): void
    {
        Schema::dropIfExists('discussion_mention_events');
    }
};
