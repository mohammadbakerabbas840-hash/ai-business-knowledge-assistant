<?php

namespace App\Models;

use Illuminate\Database\Eloquent\Model;

class WorkspaceReview extends Model
{
    protected $guarded = ['id'];

    protected function casts(): array
    {
        return ['deadline' => 'immutable_datetime', 'subject_revision' => 'integer', 'revision' => 'integer'];
    }
}
