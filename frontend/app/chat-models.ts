export type Model = { id: string; label: string };
export type ModelProvider = 'openai' | 'gemini' | 'local';

export function parseChatModels(payload: unknown): Model[] {
  if (!Array.isArray(payload)) throw new Error('Invalid model catalog');
  return payload.map((entry: unknown) => {
    if (typeof entry !== 'object' || entry === null || !('id' in entry) || !('label' in entry)
      || typeof entry.id !== 'string' || !entry.id.trim() || typeof entry.label !== 'string' || !entry.label.trim()) {
      throw new Error('Invalid model catalog entry');
    }
    return { id: entry.id, label: entry.label };
  });
}

export function modelProvider(id: string): ModelProvider {
  if (id === 'local-excerpts') return 'local';
  return id.startsWith('gemini/') ? 'gemini' : 'openai';
}

export function chatModelOptions(models: Model[], policy?: { allowed: boolean; pinned?: string | null; allowlist?: string[] | null }) {
  return models.filter(({ id }) => {
    const provider = modelProvider(id);
    if (!policy || provider === 'local') return true;
    if (!policy.allowed) return false;
    return (!policy.pinned || id === policy.pinned) && (!policy.allowlist || policy.allowlist.includes(id));
  });
}
