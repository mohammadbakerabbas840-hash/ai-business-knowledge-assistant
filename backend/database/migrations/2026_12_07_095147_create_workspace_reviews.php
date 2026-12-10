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
        Schema::create('workspace_reviews', function (Blueprint $table) {
            $table->id();
            $table->foreignUuid('organization_id')->constrained()->cascadeOnDelete();
            $table->foreignId('requester_id')->constrained('users')->cascadeOnDelete();
            $table->foreignId('document_id')->nullable()->constrained()->cascadeOnDelete();
            $table->foreignId('conversation_id')->nullable()->constrained()->cascadeOnDelete();
            $table->unsignedBigInteger('subject_revision');
            $table->timestamp('deadline')->nullable();
            $table->string('state', 24)->default('pending');
            $table->unsignedInteger('revision')->default(1);
            $table->timestamps();
            $table->index(['organization_id', 'requester_id', 'id']);
        });
        Schema::create('workspace_reviewers', function (Blueprint $table) {
            $table->foreignId('workspace_review_id')->constrained()->cascadeOnDelete();
            $table->foreignId('user_id')->constrained()->cascadeOnDelete();
            $table->string('state', 24)->default('pending');
            $table->primary(['workspace_review_id', 'user_id']);
            $table->index(['user_id', 'workspace_review_id']);
        });
        Schema::create('workspace_review_events', function (Blueprint $table) {
            $table->id();
            $table->foreignId('workspace_review_id')->constrained()->cascadeOnDelete();
            $table->foreignId('actor_id')->nullable()->constrained('users')->nullOnDelete();
            $table->foreignId('reviewer_id')->nullable()->constrained('users')->nullOnDelete();
            $table->string('action', 24);
            $table->text('explanation')->nullable();
            $table->timestamp('deadline')->nullable();
            $table->timestamp('created_at');
            $table->index(['workspace_review_id', 'id']);
        });
    }

    /**
     * Reverse the migrations.
     */
    public function down(): void
    {
        Schema::dropIfExists('workspace_review_events');
        Schema::dropIfExists('workspace_reviewers');
        Schema::dropIfExists('workspace_reviews');
    }
};
