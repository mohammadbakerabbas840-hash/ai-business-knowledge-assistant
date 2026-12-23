<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    public function up(): void
    {
        Schema::table('documents', function (Blueprint $table): void {
            $table->string('screening_state', 20)->default('unverified');
            $table->string('screened_sha256', 64)->nullable();
            $table->unsignedInteger('screened_version')->nullable();
            $table->unsignedBigInteger('screened_generation')->nullable();
            $table->timestamp('screened_at')->nullable();
            $table->unsignedBigInteger('screening_signature_at')->nullable();
            $table->boolean('screening_revocation_pending')->default(false);
            $table->string('screening_policy', 40)->nullable();
        });
        foreach (['conversation_documents', 'business_report_documents'] as $name) {
            Schema::table($name, function (Blueprint $table): void {
                $table->string('source_sha256', 64)->nullable();
                $table->unsignedInteger('source_version')->nullable();
            });
        }
    }

    public function down(): void
    {
        foreach (['conversation_documents', 'business_report_documents'] as $name) {
            Schema::table($name, function (Blueprint $table): void {
                $table->dropColumn(['source_sha256', 'source_version']);
            });
        }
        Schema::table('documents', function (Blueprint $table): void {
            $table->dropColumn(['screening_state', 'screened_sha256', 'screened_version',
                'screened_generation', 'screened_at', 'screening_policy', 'screening_signature_at', 'screening_revocation_pending']);
        });
    }
};
