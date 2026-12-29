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
const { blankOffsets, CourseTree } = require('../out/examples');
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
        const source = chapter(id);
        const doc = { getText: () => source, lineAt: () => ({text}), offsetAt: () => source.indexOf(text) + text.length };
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

test('Ouvrir completion inserts the handle exactly once', () => {
    const snippet = text => {
        const doc = { getText: () => text, lineAt: () => ({text}), offsetAt: () => text.length };
        const items = new AlgoCompletionProvider().provideCompletionItems(doc, { character: text.length });
        return String(items.find(i => i.label === 'Ouvrir').insertText);
    };
    assert.match(snippet('Ouv'), /^\$\{1:f\} := Ouvrir\("\$\{2:notes\.bin\}", /);
    for (const text of ['f := Ouv', 'notes=ouv', 'monFichier <- ']) {
        assert.match(snippet(text), /^Ouvrir\("\$\{1:notes\.bin\}", /);
    }
});

test('exercise selection skips comments and quoted strings', () => {
    const text = 'Écrire("__4__", __1__); // __2__\n# __3__\nval__5__ := __20__;';
    assert.deepEqual(blankOffsets(text).map(b => text.slice(b.start,b.end)), ['__1__', '__20__']);
});

test('ten chapters and five advanced topics with two exercises per topic', () => {
    const course = new CourseTree('examples');
    const roots = course.getChildren();
    assert.equal(roots.length, 11);
    assert.equal(roots[9].children.length, 15);
    assert.equal(roots[10].children.length, 5);
    for (const topic of roots[9].children) {
        assert.equal(topic.children.length, 2);
        for (const leaf of topic.children) {
            assert(blankOffsets(fs.readFileSync('examples/' + leaf.path, 'utf8')).length >= 2);
        }
    }
});
