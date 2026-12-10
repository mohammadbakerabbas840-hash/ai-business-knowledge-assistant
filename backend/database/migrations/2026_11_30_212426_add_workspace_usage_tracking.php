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
        Schema::table('organizations', fn (Blueprint $table) => $table->unsignedInteger('daily_chat_limit')->nullable());
        Schema::create('workspace_daily_requests', function (Blueprint $table) {
            $table->string('workspace_key', 64);
            $table->date('day');
            $table->unsignedBigInteger('requests')->default(0);
            $table->primary(['workspace_key', 'day']);
        });
        Schema::create('workspace_usage_events', function (Blueprint $table) {
            $table->id();
            $table->string('workspace_key', 64);
            $table->foreignId('user_id')->nullable()->constrained()->nullOnDelete();
            $table->string('model', 100)->nullable();
            $table->string('intent', 32)->nullable();
            $table->string('outcome', 32);
            $table->unsignedInteger('latency_ms');
            $table->unsignedBigInteger('generation_tokens')->nullable();
            $table->unsignedBigInteger('estimated_generation_cost_microusd')->nullable();
            $table->timestamp('created_at');
            $table->index(['workspace_key', 'created_at']);
        });
    }

    /**
     * Reverse the migrations.
     */
    public function down(): void
    {
        if (DB::table('workspace_usage_events')->exists()) {
            throw new RuntimeException('Export workspace usage before removing its schema.');
        }
        Schema::dropIfExists('workspace_usage_events');
        Schema::dropIfExists('workspace_daily_requests');
        Schema::table('organizations', fn (Blueprint $table) => $table->dropColumn('daily_chat_limit'));
    }
};
