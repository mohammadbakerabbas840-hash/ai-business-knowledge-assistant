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
        Schema::table('organizations', function (Blueprint $table) {
            $table->boolean('restricted_history')->default(false);
        });
        Schema::table('documents', function (Blueprint $table) {
            $table->boolean('restricted')->default(false);
        });
        Schema::table('conversations', function (Blueprint $table) {
            $table->boolean('tracks_access')->default(false);
        });
        Schema::create('document_access_grants', function (Blueprint $table) {
            $table->foreignId('document_id')->constrained()->cascadeOnDelete();
            $table->foreignId('user_id')->constrained()->cascadeOnDelete();
            $table->primary(['document_id', 'user_id']);
        });
        Schema::create('conversation_documents', function (Blueprint $table) {
            $table->foreignId('conversation_id')->constrained()->cascadeOnDelete();
            // Retain the document identifier after deletion so access fails closed.
            $table->unsignedBigInteger('document_id');
            $table->primary(['conversation_id', 'document_id']);
        });
    }

    /**
     * Reverse the migrations.
     */
    public function down(): void
    {
        if (DB::table('organizations')->where('restricted_history', true)->exists()) {
            throw new RuntimeException('Do not roll back document permissions while restricted history exists.');
        }
        Schema::dropIfExists('conversation_documents');
        Schema::dropIfExists('document_access_grants');
        Schema::table('conversations', fn (Blueprint $table) => $table->dropColumn('tracks_access'));
        Schema::table('documents', fn (Blueprint $table) => $table->dropColumn('restricted'));
        Schema::table('organizations', fn (Blueprint $table) => $table->dropColumn('restricted_history'));
    }
};
