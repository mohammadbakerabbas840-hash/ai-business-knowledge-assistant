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
        Schema::table('documents', function (Blueprint $table) {
            $table->char('sha256', 64)->nullable();
            $table->unique(['user_id', 'sha256']);
            $table->index(['user_id', 'id']);
        });
        Schema::table('conversations', function (Blueprint $table) {
            $table->index(['user_id', 'updated_at', 'id']);
        });
        Schema::table('messages', function (Blueprint $table) {
            $table->index(['conversation_id', 'role', 'id']);
        });
    }

    /**
     * Reverse the migrations.
     */
    public function down(): void
    {
        Schema::table('messages', function (Blueprint $table) {
            $table->dropIndex(['conversation_id', 'role', 'id']);
        });
        Schema::table('conversations', function (Blueprint $table) {
            $table->dropIndex(['user_id', 'updated_at', 'id']);
        });
        Schema::table('documents', function (Blueprint $table) {
            $table->dropIndex(['user_id', 'id']);
            $table->dropUnique(['user_id', 'sha256']);
            $table->dropColumn('sha256');
        });
    }
};
