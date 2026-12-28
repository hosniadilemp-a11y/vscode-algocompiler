const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const Module = require('node:module');
const original = Module._load;
Module._load = function(id, ...args) {
    return id === 'vscode' ? {
        CompletionItemKind: { Field: 1 },
        CompletionItem: class { constructor(label) { this.label = label; } },
        MarkdownString: String, SnippetString: String
    } : original.call(this, id, ...args);
};
const { parseAlgoDocument, AlgoCompletionProvider } = require('../out/completion');
const { formattedLines } = require('../out/editor');
Module._load = original;
const chapter = prefix => fs.readFileSync('test_chapters/' +
    fs.readdirSync('test_chapters').find(name => name.startsWith(prefix)), 'utf8');

test('variables on multiple lines, comments and strings', () => {
    const parsed = parseAlgoDocument(chapter('01') + '\n// Var ghost : Entier;');
    assert.equal(parsed.variables.size, 9);
    assert.equal(parsed.variables.get('aire'), 'Reel');
    assert(!parsed.variables.has('ghost'));
});
test('records and linked lists', () => {
    for (const [id, text, expected] of [['06', 'e.', ['nom','promo','moyenne']], ['08','curr->',['val','suiv']]]) {
        const doc = { getText: () => chapter(id), lineAt: () => ({text}) };
        const items = new AlgoCompletionProvider().provideCompletionItems(doc, { character: text.length });
        assert.deepEqual(items.map(i => i.label), expected);
    }
});
test('indentation is stable on every example', () => {
    for (let i = 1; i <= 12; i++) {
        const lines = chapter(String(i).padStart(2, '0')).split(/\r?\n/);
        const once = formattedLines(lines, '    ');
        assert.deepEqual(formattedLines(once, '    '), once);
        assert.deepEqual(once.map(x => x.trimStart()), lines.map(x => x.trimStart()));
    }
    assert.deepEqual(formattedLines(['Debut','Si x Alors','Ecrire("Fin");', 'Sinon', 'x:=1;', 'Fsi', 'Fin.'], '  '),
        ['Debut','  Si x Alors','    Ecrire("Fin");', '  Sinon', '    x:=1;', '  Fsi', 'Fin.']);
});
test('indentation configuration uses valid regular expressions', () => {
    const {indentationRules: rules} = require('../language-configuration.json');
    for (const { pattern, flags } of Object.values(rules)) { new RegExp(pattern, flags); }
});
