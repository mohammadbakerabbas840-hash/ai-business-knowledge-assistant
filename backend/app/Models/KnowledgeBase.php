<?php

namespace App\Models;

use Illuminate\Database\Eloquent\Model;

class KnowledgeBase extends Model
{
    protected $fillable = ['name', 'department', 'requires_approval', 'organization_id', 'user_id'];

    protected $casts = ['requires_approval' => 'boolean'];
}
