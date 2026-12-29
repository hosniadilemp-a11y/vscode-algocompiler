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
    await catalogSmokeTest(extension);
    const doc = await open('12');
    await vscode.commands.executeCommand('algocompiler.check');
    const diagnostics = vscode.languages.getDiagnostics(doc.uri).filter(d => d.source === 'AlgoCompiler');
    assert.equal(diagnostics.length, 1);
    assert.equal(diagnostics[0].range.start.line, 9);
    const actions = await vscode.commands.executeCommand('vscode.executeCodeActionProvider',
        doc.uri, diagnostics[0].range, 'quickfix', 10);
    assert(actions.some(action => action.title === 'Ajouter le point-virgule manquant' && action.edit));
    await debugSmokeTest(await open('03'));
    console.log('AlgoCompiler editor smoke tests passed.');
};

async function debugSmokeTest(doc) {
    let resolveStop, rejectStop, session;
    const stopped = new Promise((resolve, reject) => { resolveStop = resolve; rejectStop = reject; });
    let timer, finish, endTimer;
    const terminated = new Promise(resolve => { finish = resolve; });
    const watcher = vscode.debug.onDidTerminateDebugSession(s => {
        if (s.id === session?.id) { finish(); }
    });
    const tracker = vscode.debug.registerDebugAdapterTrackerFactory('algocompiler', {
        createDebugAdapterTracker(s) {
            session = s;
            return { onDidSendMessage(msg) {
                if (msg.event === 'stopped') { resolveStop(msg.body); }
                if (msg.event === 'terminated') { rejectStop(new Error('Terminated before reaching breakpoint')); }
            }};
        }
    });
    const breakpoint = new vscode.SourceBreakpoint(new vscode.Location(doc.uri, new vscode.Position(38, 0)));
    vscode.debug.addBreakpoints([breakpoint]);
    try {
        const started = await vscode.debug.startDebugging(vscode.workspace.getWorkspaceFolder(doc.uri), {
            type: 'algocompiler', request: 'launch', name: 'Test chapitre 03',
            program: doc.fileName, stopOnEntry: false
        });
        assert(started, 'Cannot launch AlgoCompiler debugger');
        timer = setTimeout(() => rejectStop(new Error('No debugger stop event')), 20000);
        assert.equal((await stopped).reason, 'breakpoint');
        const stack = await session.customRequest('stackTrace', {threadId: 1});
        assert.equal(stack.stackFrames[0].line, 39);
        const scopes = await session.customRequest('scopes', {frameId: 1});
        const variables = await session.customRequest('variables', {variablesReference: scopes.scopes[0].variablesReference});
        assert(variables.variables.some(v => v.name === 'trace' && v.value === '6'));
        console.log('Stopped on Algo line 39, matrix trace = 6');
        await session.customRequest('continue', {threadId: 1});
        await Promise.race([terminated, new Promise((_, reject) => {
            endTimer = setTimeout(() => reject(new Error('Session did not end')), 10000);
        })]);
    } finally {
        clearTimeout(timer);
        clearTimeout(endTimer);
        watcher.dispose();
        vscode.debug.removeBreakpoints([breakpoint]);
        tracker.dispose();

    }
}


async function catalogSmokeTest(extension) {
    const {CourseTree} = require('../out/examples');
    const tree = new CourseTree(extension.extensionPath + '/examples');
    const seen = new Set();
    function verify(entry) {
        const item = tree.getTreeItem(entry);
        assert(!seen.has(item.id), item.id);
        seen.add(item.id);
        if ('children' in entry) {
            tree.getChildren(entry).forEach(verify);
        } else {
            assert(fs.existsSync(path.join(tree.root, entry.path)), entry.path);
            assert.equal(item.command.command, 'algocompiler.openExample');
        }
    }
    const roots = tree.getChildren();
    assert.equal(roots.length, 11);
    assert.equal(roots[10].children.length, 5);
    assert.equal(tree.examples.size, 104);
    roots.forEach(verify);
    await vscode.commands.executeCommand('algocompiler.examples.focus');
    const exercise = roots[9].children[0].children[0];
    const exerciseUri = await vscode.commands.executeCommand('algocompiler.openExample', exercise.path);
    const editor = vscode.window.activeTextEditor;
    assert.equal(editor.document.uri.toString(), exerciseUri.toString());
    assert.equal(editor.document.getText(editor.selection), '__1__');
    await vscode.commands.executeCommand('algocompiler.nextBlank');
    assert.equal(editor.document.getText(editor.selection), '__2__');
    await vscode.commands.executeCommand('algocompiler.nextBlank');
    assert.equal(editor.document.getText(editor.selection), '__1__');
    await vscode.commands.executeCommand('algocompiler.check');
    const blanks = vscode.languages.getDiagnostics(exerciseUri).filter(d => d.code === 'E2.exercice');
    assert.equal(blanks.length, 2);
    assert.equal(editor.document.getText(blanks[1].range), '__2__');
    const sample = tree.chapters[6].examples[2];
    const uri = await vscode.commands.executeCommand('algocompiler.openExample', sample.path);
    const doc = await vscode.workspace.openTextDocument(uri);
    assert.equal(doc.languageId, 'algo');
    assert(doc.getText().includes('f := Ouvrir("etudiants_tp.bin", Lecture);'));
    assert(doc.getText().includes('Pointer(f, -Taille(Etudiant));'));
    assert.notEqual(uri.fsPath, path.join(tree.root, sample.path));
    const pos = doc.positionAt(doc.getText().indexOf('Pointer(f, Taille') + 3);
    const items = await vscode.commands.executeCommand('vscode.executeCompletionItemProvider', uri, pos);
    assert(items.items.some(item => item.label === 'Pointer'));
    await vscode.commands.executeCommand('algocompiler.check');
    assert(!vscode.languages.getDiagnostics(uri).some(d => d.source === 'AlgoCompiler'));
    const {execFileSync} = require('node:child_process');
    const cli = path.join(extension.extensionPath, 'python', 'compiler_cli.py');
    const dir = fs.mkdtempSync(path.join(require('node:os').tmpdir(), 'algo-exemple-'));
    try {
        const script = path.join(dir, 'copie.algo');
        fs.copyFileSync(uri.fsPath, script);
        const result = execFileSync(process.platform === 'win32' ? 'python' : 'python3',
            [cli, '--run', script], {encoding:'utf8', timeout:15000});
        assert(result.includes('102 16.5 Vrai'));
        const data = vscode.Uri.file(path.join(dir, 'etudiants_tp.bin'));
        const preview = await vscode.commands.executeCommand('algocompiler.inspectBinary', data);
        assert.equal(preview.scheme,'algocompiler-bin');
        const view = await vscode.workspace.openTextDocument(preview);
        assert(view.getText().includes('39 octets'));
        assert(view.getText().includes('16.5'));
        console.log('Catalog 10+5, 74 examples, 30 exercises, blank selection, writable copy, file syntax, byte cursor and bin preview passed.');
    } finally {
        fs.rmSync(dir, {recursive:true,force:true});
    }
}
