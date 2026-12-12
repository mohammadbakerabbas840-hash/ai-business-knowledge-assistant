export type Model = { id: string; label: string };
export type ModelProvider = 'openai' | 'gemini' | 'local';

export function modelProvider(id: string): ModelProvider {
  if (id === 'local-excerpts') return 'local';
  return id.startsWith('gemini/') ? 'gemini' : 'openai';
}

export function chatModelOptions(models: Model[], policy?: { allowed: boolean; pinned?: string | null }) {
  return models.filter(({ id }) => {
    const provider = modelProvider(id);
    if (!policy || provider === 'local') return true;
    if (!policy.allowed) return false;
    return policy.pinned ? id === policy.pinned : provider === 'openai';
  });
}
