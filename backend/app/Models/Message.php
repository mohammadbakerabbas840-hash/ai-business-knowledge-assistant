<?php

namespace App\Models;

use Illuminate\Database\Eloquent\Model;

class Message extends Model
{
    protected $guarded = ['id'];

    protected $casts = ['sources' => 'array', 'context_document_ids' => 'array'];

    protected $hidden = ['context_document_ids', 'client_turn_key'];
}
