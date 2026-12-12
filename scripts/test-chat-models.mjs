import assert from 'node:assert/strict';
import test from 'node:test';
import { chatModelOptions, parseChatModels } from '../frontend/app/chat-models.ts';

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

test('organizations require provider consent and an explicit pin for Gemini', () => {
  assert.deepEqual(chatModelOptions([openai, gemini], { allowed: false, pinned: gemini.id }), []);
  assert.deepEqual(chatModelOptions([openai, gemini], { allowed: true }), [openai]);
  assert.deepEqual(chatModelOptions([openai, gemini], { allowed: true, pinned: gemini.id }), [gemini]);
  assert.deepEqual(chatModelOptions([openai, gemini], { allowed: true, pinned: openai.id }), [openai]);
});

test('a missing pin is never offered and local mode keeps its available model', () => {
  assert.deepEqual(chatModelOptions([openai], { allowed: true, pinned: gemini.id }), []);
  assert.deepEqual(chatModelOptions([local], { allowed: false, pinned: gemini.id }), [local]);
});
