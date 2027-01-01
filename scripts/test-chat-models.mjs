import assert from 'node:assert/strict';
import test from 'node:test';
import { chatModelOptions, chatModelPickerEntries, parseChatModels } from '../frontend/app/chat-models.ts';

const openai = { id: 'configured-openai', label: 'Configured OpenAI' };
const gemini = { id: 'gemini/configured-gemini', label: 'Configured Gemini' };
const local = { id: 'local-excerpts', label: 'Local excerpts' };

test('the model catalog accepts the API array contract and rejects malformed responses', () => {
  const catalog = [
    { id: 'gpt-4.1-mini', label: 'gpt-4.1-mini' },
    { id: 'gemini/gemini-3.1-flash-lite', label: 'Gemini · gemini-3.1-flash-lite' },
  ];
  assert.deepEqual(parseChatModels(catalog), catalog);
  assert.deepEqual(parseChatModels([]), []);
  assert.throws(() => parseChatModels({ data: catalog }), /Invalid model catalog/);
  assert.throws(() => parseChatModels([{ id: 'gpt-4.1-mini' }]), /Invalid model catalog entry/);
});

test('personal workspaces can select both configured providers', () => {
  assert.deepEqual(chatModelOptions([openai, gemini]), [openai, gemini]);
});

test('organization consent, pins, and allowlists govern selection', () => {
  assert.deepEqual(chatModelOptions([openai, gemini], { allowed: false, pinned: gemini.id }), []);
  assert.deepEqual(chatModelOptions([openai, gemini], { allowed: true }), [openai, gemini]);
  assert.deepEqual(chatModelOptions([openai, gemini], { allowed: true, pinned: gemini.id }), [gemini]);
  assert.deepEqual(chatModelOptions([openai, gemini], { allowed: true, pinned: openai.id }), [openai]);
  assert.deepEqual(chatModelOptions([openai, gemini], { allowed: true, allowlist: [gemini.id] }), [gemini]);
  assert.deepEqual(chatModelOptions([openai, gemini], { allowed: true, pinned: openai.id, allowlist: [gemini.id] }), []);
});

test('local mode displays the configured external pair without making it selectable', () => {
  assert.deepEqual(chatModelPickerEntries([local], [local], { selected: '' }), [
    { ...local, available: true },
    { id: 'gpt-4.1-mini', label: 'GPT-4.1 Mini', available: false },
    { id: 'gemini/gemini-3.1-flash-lite', label: 'Gemini 3.1 Flash-Lite', available: false },
  ]);
});

test('catalog errors and workspace preferences never make missing models selectable', () => {
  const entries = chatModelPickerEntries([], [], { selected: openai.id, pinned: gemini.id, allowlist: [openai.id] });
  assert.equal(entries.length, 4);
  assert.deepEqual(entries.slice(-2).map(entry => entry.id), [openai.id, gemini.id]);
  assert(entries.every(entry => !entry.available));
});

test('restricted catalog entries stay visible and only usable choices are enabled', () => {
  const catalog = [local, openai, gemini];
  const selectable = chatModelOptions(catalog, { allowed: true, allowlist: [gemini.id] });
  assert.deepEqual(chatModelPickerEntries(catalog, selectable, { selected: openai.id }), [
    { ...local, available: true }, { ...openai, available: false }, { ...gemini, available: true },
  ]);
});

test('a missing pin is never offered and local mode keeps its available model', () => {
  assert.deepEqual(chatModelOptions([openai], { allowed: true, pinned: gemini.id }), []);
  assert.deepEqual(chatModelOptions([local], { allowed: false, pinned: gemini.id }), [local]);
});
