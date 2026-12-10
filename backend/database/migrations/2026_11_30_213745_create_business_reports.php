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
        Schema::create('business_reports', function (Blueprint $table) {
            $table->id();
            $table->foreignId('user_id')->constrained()->cascadeOnDelete();
            $table->foreignUuid('organization_id')->nullable()->constrained()->restrictOnDelete();
            $table->string('title', 120);
            $table->string('template', 24);
            $table->string('model', 100);
            $table->text('body');
            $table->json('sources');
            $table->timestamp('edited_at')->nullable();
            $table->timestamps();
            $table->index(['user_id', 'organization_id', 'id']);
        });
        Schema::create('business_report_documents', function (Blueprint $table) {
            $table->foreignId('business_report_id')->constrained()->cascadeOnDelete();
            $table->unsignedBigInteger('document_id');
            $table->primary(['business_report_id', 'document_id']);
        });
    }

    /**
     * Reverse the migrations.
     */
    public function down(): void
    {
        if (DB::table('business_reports')->exists()) {
            throw new RuntimeException('Export the report drafts before removing their schema.');
        }
        Schema::dropIfExists('business_report_documents');
        Schema::dropIfExists('business_reports');
    }
};
