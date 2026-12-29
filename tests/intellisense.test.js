const test = require('node:test');
const assert = require('node:assert/strict');
const Module = require('node:module');
const original = Module._load;
class Label { constructor(label) { this.label = label; } }
const vscode = {
    CompletionItemKind: {}, CompletionItem: Label, SignatureHelp: class {},
    SnippetString: String, MarkdownString: String,
    ParameterInformation: Label, SignatureInformation: Label,
    Range: class { constructor(start, end) { Object.assign(this, {start, end}); } },
    Location: class { constructor(uri, range) { Object.assign(this, {uri, range}); } }
};
Module._load = function(id, ...args) {
    return id === 'vscode' ? vscode : original.call(this, id, ...args);
};
const { AlgoCompletionProvider, AlgoSignatureProvider, AlgoNavigation } = require('../out/completion');
const { modelFor } = require('../out/language');
Module._load = original;

const header = `Type Noeud = Enregistrement
Debut
    val, cle : Entier;
    suiv : ^Noeud;
Fin;
Type Groupe = Enregistrement
Debut
    membres[3] : Noeud;
Fin;
Fonction Note(n : Entier, coeff : Reel) : Reel;
Var local : Reel;
Debut Retourner n * coeff; Fin;
Procedure Modifier(Var n : Entier, k : Entier)
Var cache : Entier;
Debut n := k; Fin;
Algorithme Test;
Const limite = 5;
Var promo[4]:Groupe; p:^Noeud; n:Entier; x:Reel; notes:Fichier de Noeud; mot[8]:Chaine;
Debut
`;

function cursor(raw) {
    const at = raw.indexOf('|');
    assert(at >= 0);
    const text = raw.replace('|','');
    const row = text.slice(0, at).split('\n').length - 1;
    const character = at - text.lastIndexOf('\n', at - 1) - 1;
    return [{
        getText: () => text, offsetAt: () => at, positionAt: n => n,
        lineAt: () => ({text: text.split('\n')[row]}), version: 1, uri: 'ex.algo'
    }, {line: row, character}];
}
const items = suffix => new AlgoCompletionProvider().provideCompletionItems(...cursor(header + suffix));
const labels = suffix => items(suffix).map(i => i.label);
const item = (suffix, name) => items(suffix).find(i => i.label === name);
const help = suffix => new AlgoSignatureProvider().provideSignatureHelp(...cursor(header + suffix));

test('fields resolve through records, nested indices, pointers and dereferences', () => {
    const fields = ['val', 'cle', 'suiv'];
    for (const code of ['p->|', 'p->suiv->|', 'p^.|', 'promo[n].membres[Max(1, n)].|',
                        'promo[n].membres[1].suiv->v|']) {
        assert.deepEqual(labels(code), fields, code);
    }
    assert.deepEqual(labels('promo[1].|'), ['membres']);
    for (const code of ['p.|','promo.|','x->|','n.|','p->val.|']) {
        assert.deepEqual(labels(code), [], code);
    }
});

test('never suggest in comments or strings, including incomplete literals', () => {
    for (const code of ['// p->|', '# p->|', 'Ecrire("p->|");', 'Ecrire("abc|', "c := 'v|"]) {
        assert.deepEqual(labels(code), [], code);
        assert.equal(help(code), undefined);
    }
    assert(labels('Ecrire("a,b", |').includes('x'));
});

test('type and file contexts offer applicable completions', () => {
    assert.deepEqual(labels('notes := Ouvrir("a,b.bin", |'), ['Lecture','Ecriture','MiseAJour','Ajout']);
    for (const name of ['Pointer', 'Fermer', 'FinFichier', 'Position', 'TailleFichier']) {
        assert.deepEqual(labels(name+'(|'), ['notes']);
    }
    assert.deepEqual(labels('Liberer(|'), ['p']);
    assert(labels('Var autre : ^|').includes('Noeud'));
    assert(!labels('Var autre : ^|').includes('Ecrire'));
    assert(labels('Taille(|').includes('Noeud'));
    assert.equal(String(item('Poi|','Pointer').insertText),'Pointer(${1:notes}, Taille(${2:Noeud}));');
    assert.equal(String(item('p := Al|','Allouer').insertText),'Allouer(Taille(${1:Noeud}))');
});

test('respect scope, argument type, and writable parameters', () => {
    assert(!labels('|').some(s => ['local', 'cache', 'coeff', 'Retourner'].includes(s)));
    assert(!labels('Lire(|').includes('limite'));
    assert(!labels('Modifier(|').includes('limite'));
    assert(item('Modifier(|','n').sortText < item('Modifier(|','x').sortText);
    assert(item('Note(n, |','x').sortText < item('Note(n, |','n').sortText);
    const inner = cursor(header.replace('Retourner n', '|\nRetourner n'));
    const local = new AlgoCompletionProvider().provideCompletionItems(...inner).map(i => i.label);
    assert(local.includes('local') && local.includes('coeff') && local.includes('Retourner'));
    assert(!local.includes('cache'));
    assert.equal(local.filter(n => n === 'n').length, 1);
});

test('insertions reuse parentheses and avoid duplicate semicolons', () => {
    assert.equal(String(item('Modi|;', 'Modifier').insertText), 'Modifier(${1:n}, ${2:k})');
    assert.equal(String(item('Modi|', 'Modifier').insertText), 'Modifier(${1:n}, ${2:k});');
    assert.equal(item('Modi|(n, 2);', 'Modifier').insertText, undefined);
    assert(!labels('x := |').includes('Modifier'));
    assert.equal(String(item('x := No|', 'Note').insertText), 'Note(${1:n}, ${2:coeff})');
    assert.equal(item('No|','Note').command.command, 'editor.action.triggerParameterHints');
});

test('signature help tracks nesting, quoted commas, and binary I/O', () => {
    const info = help('Note(Max(1, n), |');
    assert.equal(info.activeParameter, 1);
    assert.deepEqual(info.signatures[0].parameters.map(p => p.label), ['n : Entier','coeff : Reel']);
    assert.equal(help('Note(n, Max(2, 3, |').signatures[0].label.split('(')[0], 'Max');
    assert.equal(help('Ouvrir("a,b.bin", |').activeParameter, 1);
    assert.equal(help('Lire(notes, |').activeSignature, 1);
    assert.equal(help('Lire(n, |').activeSignature, 0);
    assert.equal(help('Ecrire(n); |'), undefined);
});

test('navigation resolves shadowing, referent fields, and ignores comments', () => {
    const nav = new AlgoNavigation();
    const [doc,pos] = cursor(header + 'Ecrire(n|,n); // n');
    const start = doc.getText().indexOf('n:Entier;');
    assert.equal(nav.provideDefinition(doc,pos).range.start, start);
    assert.equal(nav.provideReferences(doc,pos,{includeDeclaration:false}).length,2);
    assert.equal(nav.provideReferences(doc,pos,{includeDeclaration:true}).length,3);
    const field = cursor(header + 'Ecrire(p->va|l);');
    assert.equal(nav.provideDefinition(...field).range.start, header.indexOf('val,'));
    const param = cursor(header.replace('Retourner n', 'Retourner n|'));
    assert.equal(nav.provideDefinition(...param).range.start, header.indexOf('n : Entier'));
});

test('document cache follows edits and incomplete syntax', () => {
    const [doc] = cursor(header + 'p->|');
    const first = modelFor(doc);
    assert.equal(modelFor(doc), first);
    doc.version++;
    doc.getText = () => 'Procedure Exemple(Var n:Entier)\nVar z:Reel;\nDebut\n Ecrire(';
    assert.notEqual(modelFor(doc), first);
    assert(modelFor(doc).visible(doc.getText().length - 1).has('z'));
});
