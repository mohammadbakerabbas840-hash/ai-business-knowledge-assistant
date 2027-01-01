<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::table('users', function (Blueprint $table) {
            $table->boolean('allows_provider_processing')->default(false);
            $table->unsignedBigInteger('provider_daily_budget_microusd')->nullable();
        });
        Schema::table('organizations', function (Blueprint $table) {
            $table->unsignedBigInteger('provider_daily_budget_microusd')->nullable();
            $table->json('provider_allowed_models')->nullable();
        });
        Schema::table('conversations', function (Blueprint $table) {
            $table->string('preferred_model', 100)->nullable();
        });
    }

    public function down(): void
    {
        Schema::table('conversations', fn (Blueprint $table) => $table->dropColumn('preferred_model'));
        Schema::table('organizations', fn (Blueprint $table) => $table->dropColumn(['provider_daily_budget_microusd', 'provider_allowed_models']));
        Schema::table('users', fn (Blueprint $table) => $table->dropColumn(['allows_provider_processing', 'provider_daily_budget_microusd']));
    }
};
