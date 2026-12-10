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
        Schema::table('review_notifications', function (Blueprint $table) {
            $table->string('activity_action', 32)->nullable();
            $table->string('activity_key', 100)->nullable();
            $table->foreignId('activity_document_id')->nullable()->constrained('documents')->cascadeOnDelete();
            $table->foreignId('activity_conversation_id')->nullable()->constrained('conversations')->cascadeOnDelete();
            $table->foreignId('discussion_event_id')->nullable()->constrained()->cascadeOnDelete();
            $table->foreignId('invitation_id')->nullable()->constrained('workspace_invitations')->cascadeOnDelete();
            $table->boolean('account_scope')->default(false);
            $table->unique(['organization_id', 'user_id', 'activity_key']);
            $table->index(['user_id', 'account_scope', 'id']);
        });
        Schema::table('review_notification_preferences', function (Blueprint $table) {
            $table->boolean('activity_enabled')->default(true);
        });
    }

    /**
     * Reverse the migrations.
     */
    public function down(): void
    {
        Schema::table('review_notifications', function (Blueprint $table) {
            $table->dropUnique(['organization_id', 'user_id', 'activity_key']);
            $table->dropIndex(['user_id', 'account_scope', 'id']);
            $table->dropConstrainedForeignId('activity_document_id');
            $table->dropConstrainedForeignId('activity_conversation_id');
            $table->dropConstrainedForeignId('discussion_event_id');
            $table->dropConstrainedForeignId('invitation_id');
            $table->dropColumn(['activity_action', 'activity_key', 'account_scope']);
        });
        Schema::table('review_notification_preferences', function (Blueprint $table) {
            $table->dropColumn('activity_enabled');
        });
    }
};
