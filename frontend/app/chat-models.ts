export type Model = { id: string; label: string };
export type ModelProvider = 'openai' | 'gemini' | 'local';
export type ModelPickerEntry = Model & { available: boolean };

// Local-mode catalogs omit external models. These names are display-only unless the live catalog allows them.
const externalModelNames = new Map([
  ['gpt-4.1-mini', 'GPT-4.1 Mini'],
  ['gemini/gemini-3.1-flash-lite', 'Gemini 3.1 Flash-Lite'],
]);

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

export function chatModelPickerEntries(
  catalog: Model[],
  selectable: Model[],
  { selected, pinned, allowlist }: { selected: string; pinned?: string | null; allowlist?: string[] | null },
): ModelPickerEntry[] {
  const entries = new Map(catalog.map(model => [model.id, model]));
  const available = new Set(selectable.map(model => model.id));
  const informational = catalog.every(model => modelProvider(model.id) === 'local') ? externalModelNames.keys() : [];
  for (const id of [...informational, ...(allowlist ?? []), pinned, selected]) {
    if (id && !entries.has(id)) entries.set(id, { id, label: id });
  }
  return Array.from(entries.values(), model => ({
    id: model.id, label: externalModelNames.get(model.id) ?? model.label,
    available: available.has(model.id),
  }));
}
