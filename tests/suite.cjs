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
