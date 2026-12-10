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
        Schema::create('answer_feedback', function (Blueprint $table) {
            $table->id();
            $table->string('workspace_key', 64);
            $table->foreignId('message_id')->unique()->constrained()->cascadeOnDelete();
            $table->string('rating', 12);
            $table->string('category', 24)->nullable();
            $table->text('note')->nullable();
            $table->text('suggested_question')->nullable();
            $table->text('expected_answer')->nullable();
            $table->string('status', 12)->default('pending');
            $table->foreignId('reviewer_id')->nullable()->constrained('users')->nullOnDelete();
            $table->timestamp('reviewed_at')->nullable();
            $table->timestamps();
            $table->index(['workspace_key', 'status', 'id']);
        });
    }

    /**
     * Reverse the migrations.
     */
    public function down(): void
    {
        if (DB::table('answer_feedback')->exists()) {
            throw new RuntimeException('Export feedback before removing its schema.');
        }
        Schema::dropIfExists('answer_feedback');
    }
};
