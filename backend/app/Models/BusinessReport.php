<?php

namespace App\Models;

use Illuminate\Database\Eloquent\Model;

class BusinessReport extends Model
{
    protected $guarded = ['id'];

    protected $casts = ['sources' => 'array', 'edited_at' => 'datetime'];
}
