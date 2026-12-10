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
        Schema::create('review_notifications', function (Blueprint $table) {
            $table->id();
            $table->foreignUuid('organization_id')->constrained()->cascadeOnDelete();
            $table->foreignId('event_id')->nullable()->constrained('workspace_review_events')->cascadeOnDelete();
            $table->foreignId('mention_event_id')->nullable()->constrained('discussion_mention_events')->cascadeOnDelete();
            $table->foreignId('user_id')->constrained()->cascadeOnDelete();
            $table->timestamp('created_at');
            $table->timestamp('read_at')->nullable();
            $table->unique(['event_id', 'user_id']);
            $table->unique('mention_event_id');
            $table->index(['user_id', 'organization_id', 'id']);
            $table->index('created_at');
        });
        Schema::create('review_notification_preferences', function (Blueprint $table) {
            $table->foreignUuid('organization_id')->constrained()->cascadeOnDelete();
            $table->foreignId('user_id')->constrained()->cascadeOnDelete();
            $table->boolean('enabled')->default(true);
            $table->boolean('mentions_enabled')->default(true);
            $table->primary(['organization_id', 'user_id']);
        });
    }

    /**
     * Reverse the migrations.
     */
    public function down(): void
    {
        Schema::dropIfExists('review_notification_preferences');
        Schema::dropIfExists('review_notifications');
    }
};
