<?php

namespace App\Http\Controllers;

use App\Models\User;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Hash;
use Illuminate\Validation\Rules\Password;
use Illuminate\Validation\ValidationException;

class AuthController extends Controller
{
    public function register(Request $request): JsonResponse
    {
        $data = $request->validate([
            'name' => ['required', 'string', 'max:100'],
            'email' => ['required', 'email', 'max:255', 'unique:users'],
            'password' => ['required', 'confirmed', Password::min(12)],
            'locale' => ['sometimes', 'in:en,ar'],
        ]);
        $user = User::create($data);

        return $this->issueToken($user, 201);
    }

    public function login(Request $request): JsonResponse
    {
        $data = $request->validate(['email' => ['required', 'email'], 'password' => ['required', 'string']]);
        $user = User::where('email', $data['email'])->first();
        if (! $user || ! Hash::check($data['password'], $user->password)) {
            throw ValidationException::withMessages(['email' => [__('Invalid email or password.')]]);
        }

        return $this->issueToken($user, 200);
    }

    private function issueToken(User $user, int $status): JsonResponse
    {
        return response()->json([
            'user' => $user,
            'token' => $user->createToken('api', ['*'], now()->addDays(7))->plainTextToken,
        ], $status)->header('Cache-Control', 'private, no-store');
    }

    public function updateLocale(Request $request): JsonResponse
    {
        $data = $request->validate(['locale' => ['required', 'in:en,ar']]);
        $request->user()->update($data);

        return response()->json($data)->header('Cache-Control', 'private, no-store');
    }

    public function updateProviderPolicy(Request $request): JsonResponse
    {
        $data = $request->validate([
            'allows_provider_processing' => ['required', 'boolean'],
            'provider_daily_budget_microusd' => ['sometimes', 'nullable', 'integer', 'min:0', 'max:1000000000'],
        ]);
        $user = $request->user();
        $user->forceFill($data)->save();

        return response()->json($user->only(['allows_provider_processing', 'provider_daily_budget_microusd']))
            ->header('Cache-Control', 'private, no-store');
    }

    public function logout(Request $request)
    {
        $request->user()->currentAccessToken()->delete();

        return response()->noContent();
    }
}
