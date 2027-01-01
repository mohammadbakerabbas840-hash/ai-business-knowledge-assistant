<?php

namespace App\Services;

use Closure;
use Illuminate\Http\Request;
use Symfony\Component\HttpFoundation\Response;

final class ProviderQualification
{
    public function enabled(): bool
    {
        return ! in_array(config('ai.qualification.only'), [false, 'false', '0', 0, null, ''], true);
    }

    /** @return array{organization: string, operator: string, document: string, sha256: string, models: list<string>} */
    public function scope(): array
    {
        $values = config('ai.qualification');
        abort_unless(in_array($values['only'], [true, 'true', '1', 1], true), 503);
        $models = explode(',', (string) $values['models']);
        sort($models, SORT_STRING);
        abort_unless(
            preg_match('/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/D', (string) $values['organization'])
            && preg_match('/^[1-9][0-9]{0,17}$/D', (string) $values['operator'])
            && preg_match('/^[1-9][0-9]{0,17}$/D', (string) $values['document'])
            && preg_match('/^[0-9a-f]{64}$/D', (string) $values['sha256'])
            && count($models) === 2
            && count(array_filter($models, fn (string $model) => preg_match('/^gemini\/gemini-[a-z0-9][a-z0-9.-]{0,84}$/D', $model))) === 1
            && count(array_filter($models, fn (string $model) => preg_match('/^(?!gemini\/|local-)[A-Za-z0-9][A-Za-z0-9_.:+\/-]{0,99}$/D', $model))) === 1,
            503
        );

        return [
            'organization' => (string) $values['organization'], 'operator' => (string) $values['operator'],
            'document' => (string) $values['document'], 'sha256' => (string) $values['sha256'], 'models' => $models,
        ];
    }

    public function handle(Request $request, Closure $next): Response
    {
        if ($this->enabled() && ! $request->isMethodSafe()) {
            abort_if($request->is('api/register', 'api/user/provider-policy', 'api/organizations',
                'api/organizations/*/limits', 'api/organizations/*/members', 'api/organizations/*/members/*',
                'api/organizations/*/invitations', 'api/organizations/*/invitations/*', 'api/workspace-invitations/*',
                'api/documents/*/access', 'api/documents/*/metadata', 'api/documents/*/publish',
                'api/knowledge-bases', 'api/knowledge-bases/*')
                || ($request->is('api/documents') && $request->isMethod('POST'))
                || ($request->is('api/documents/*') && $request->isMethod('DELETE')),
                403, 'This change is locked during provider qualification.');
        }

        return $next($request);
    }

    public function authorizeReindex(Workspace $workspace, int $document): void
    {
        if (! $this->enabled()) {
            return;
        }
        $scope = $this->scope();
        abort_unless((string) $workspace->userId === $scope['operator'] && $workspace->organizationId === $scope['organization']
            && (string) $document === $scope['document']
            && $workspace->documents()->whereKey($document)->where('sha256', $scope['sha256'])->exists(), 403);
    }

    public function fingerprint(array $scope): string
    {
        return hash('sha256', implode(',', [$scope['organization'], $scope['operator'], $scope['document'], $scope['sha256'], ...$scope['models']]));
    }
}
