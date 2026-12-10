import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const root = fileURLToPath(new URL('./app/', import.meta.url));
const visibleAttributes = new Set(['aria-label', 'title', 'placeholder', 'alt']);
const exceptions = JSON.parse(readFileSync(new URL('./interface-audit-exceptions.json', import.meta.url), 'utf8'));
const findings = {};
const excluded = [];
const dynamicCandidates = [];

function keys(fileName, objectName) {
  const file = ts.createSourceFile(fileName, readFileSync(join(root, fileName), 'utf8'), ts.ScriptTarget.Latest, true);
  for (const statement of file.statements) {
    if (!ts.isVariableStatement(statement)) continue;
    for (const declaration of statement.declarationList.declarations) {
      if (declaration.name.getText(file) !== objectName) continue;
      let object = declaration.initializer;
      if (object && ts.isAsExpression(object)) object = object.expression;
      if (!object || !ts.isObjectLiteralExpression(object)) throw new Error(objectName + ' must be a translation object');
      const result = new Set();
      for (const property of object.properties) {
        if (!ts.isPropertyAssignment(property) || !ts.isStringLiteral(property.initializer) || !property.initializer.text.trim()) {
          throw new Error('Invalid translation in ' + objectName);
        }
        const key = property.name.text;
        if (result.has(key)) throw new Error('Duplicate translation key ' + key);
        result.add(key);
      }
      return result;
    }
  }
  throw new Error('Translation object unavailable: ' + objectName);
}

const english = keys('interface-copy.ts', 'en');
const arabic = keys('interface-copy.ts', 'ar');
const featureKeys = keys('interface-feature-copy.ts', 'featureCopy');
const missingKeys = [...english].filter(key => !arabic.has(key));
const extraKeys = [...arabic].filter(key => !english.has(key));

for (const name of readdirSync(root).filter(file => file.endsWith('.tsx')).sort()) {
  const file = ts.createSourceFile(name, readFileSync(join(root, name), 'utf8'), ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const literals = [];
  function record(node, text, dynamic = false) {
    const value = text.replace(/\s+/g, ' ').trim();
    if (!/[A-Za-z]{2}/.test(value)) return;
    const item = { line: file.getLineAndCharacterOfPosition(node.getStart(file)).line + 1, text: value };
    const exception = exceptions.find(entry => entry.file === name && entry.text === value && entry.reason?.trim());
    if (exception) excluded.push({ ...item, file: name, reason: exception.reason });
    else if (dynamic) dynamicCandidates.push({ ...item, file: name });
    else literals.push(item);
  }
  function inspectExpression(node) {
    if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) record(node, node.text, true);
    else if (ts.isConditionalExpression(node)) {
      inspectExpression(node.whenTrue);
      inspectExpression(node.whenFalse);
    } else if (ts.isBinaryExpression(node) && [ts.SyntaxKind.PlusToken, ts.SyntaxKind.BarBarToken, ts.SyntaxKind.QuestionQuestionToken]
      .includes(node.operatorToken.kind)) {
      inspectExpression(node.left);
      inspectExpression(node.right);
    }
  }
  function visit(node) {
    if (ts.isJsxText(node)) record(node, node.text);
    if (ts.isJsxAttribute(node) && visibleAttributes.has(node.name.getText(file))) {
      if (node.initializer && ts.isStringLiteral(node.initializer)) record(node, node.initializer.text);
    }
    if (ts.isJsxExpression(node) && node.expression && (!ts.isJsxAttribute(node.parent)
      || visibleAttributes.has(node.parent.name.getText(file)))) inspectExpression(node.expression);
    ts.forEachChild(node, visit);
  }
  visit(file);
  if (literals.length) findings[name] = literals;
}

const untranslatedCandidates = Object.values(findings).flat().length;
const staleExceptions = exceptions.filter(entry => !excluded.some(item => item.file === entry.file && item.text === entry.text));
console.log(JSON.stringify({ scope: 'JSX text, accessibility attributes and direct dynamic text expressions',
  dictionaries: { shellKeys: english.size, bilingualFeatureKeys: featureKeys.size, missingKeys, extraKeys },
  untranslatedCandidates, dynamicCandidates, excluded, staleExceptions, files: findings }, null, 2));
if (untranslatedCandidates || dynamicCandidates.length || staleExceptions.length || missingKeys.length || extraKeys.length) {
  process.exitCode = 1;
}
