const assert = require('node:assert/strict');
const vscode = require('vscode');
const fs = require('node:fs');
const path = require('node:path');

exports.run = async () => {
    const folder = path.resolve(__dirname, '..', 'test_chapters');
    const extension = vscode.extensions.getExtension('algocompiler.algocompiler');
    assert(extension);
    await extension.activate();
    const open = async (id) => {
        const file = fs.readdirSync(folder).find(f => f.startsWith(id));
        const doc = await vscode.workspace.openTextDocument(path.join(folder, file));
        await vscode.window.showTextDocument(doc);
        assert.equal(doc.languageId, 'algo');
        return doc;
    };
    for (const [id, prefix, field] of [['06','e.nom :=','promo'],['08','curr->val','suiv']]) {
        const doc = await open(id);
        const index = doc.getText().indexOf(prefix);
        assert(index >= 0);
        const position = doc.positionAt(index + (id === '06' ? 2 : 6));
        const res = await vscode.commands.executeCommand('vscode.executeCompletionItemProvider', doc.uri, position);
        assert(res.items.some(item => item.label === field), field);
    }
    const doc = await open('12');
    await vscode.commands.executeCommand('algocompiler.check');
    const diagnostics = vscode.languages.getDiagnostics(doc.uri).filter(d => d.source === 'AlgoCompiler');
    assert.equal(diagnostics.length, 1);
    assert.equal(diagnostics[0].range.start.line, 9);
    const actions = await vscode.commands.executeCommand('vscode.executeCodeActionProvider',
        doc.uri, diagnostics[0].range, 'quickfix', 10);
    assert(actions.some(action => action.title === 'Ajouter le point-virgule manquant' && action.edit));
    console.log('AlgoCompiler editor smoke tests passed.');
};
