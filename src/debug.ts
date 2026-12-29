import * as crypto from 'crypto';
import * as path from 'path';
import * as vscode from 'vscode';

const type = 'algocompiler';
const memoryId = 'algocompiler.debugMemory';

class MemoryView implements vscode.WebviewViewProvider {
    private view?: vscode.WebviewView;
    private payload: unknown;
    private media: vscode.Uri;

    constructor(root: vscode.Uri) {
        this.media = vscode.Uri.joinPath(root, 'media');
    }

    update(payload?: unknown): void {
        this.payload = payload;
        if (this.view) {
            void this.view.webview.postMessage({ type: 'memory', payload });
        }
    }

    resolveWebviewView(view: vscode.WebviewView): void {
        this.view = view;
        const web = view.webview;
        web.options = { enableScripts: true, localResourceRoots: [this.media] };
        const nonce = crypto.randomBytes(18).toString('hex');
        const uri = (name: string) => web.asWebviewUri(vscode.Uri.joinPath(this.media, name));
        const listener = web.onDidReceiveMessage(msg => {
            if (msg === 'ready') { this.update(this.payload); }
        });
        web.html = `<!doctype html>
<html lang="fr"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src ${web.cspSource}; script-src 'nonce-${nonce}'">
<link rel="stylesheet" href="${uri('memory.css')}">
<title>Mémoire de l’algorithme</title></head>
<body><main id="memory">Avancez jusqu’à la première instruction.</main>
<script nonce="${nonce}" src="${uri('memory.js')}"></script></body></html>`;
        view.onDidDispose(() => {
            listener.dispose();
            if (this.view === view) { this.view = undefined; }
        });
    }
}

export function registerDebugger(context: vscode.ExtensionContext, getPython: () => string): void {
    const memory = new MemoryView(context.extensionUri);
    const defaults = (program: string) => ({
        name: 'Déboguer l’algorithme', type, request: 'launch', program, stopOnEntry: true
    });
    let owner: string | undefined;
    const inputs = new Map<string, vscode.CancellationTokenSource>();
    context.subscriptions.push(
        vscode.window.registerWebviewViewProvider(memoryId, memory),
        vscode.debug.registerDebugConfigurationProvider(type, {
            resolveDebugConfiguration(_folder, config) {
                if (!vscode.workspace.isTrusted) { return undefined; }
                const doc = vscode.window.activeTextEditor?.document;
                if (!config.program && (!doc || doc.languageId !== 'algo' || doc.isUntitled)) {
                    void vscode.window.showWarningMessage('Ouvrez un fichier .algo enregistré.');
                    return undefined;
                }
                return {
                    ...defaults(doc?.fileName || ''),
                    initializationSeed: vscode.workspace.getConfiguration('algocompiler').get('initializationSeed', -1),
                    maxSteps: vscode.workspace.getConfiguration('algocompiler').get('maxSteps', 1000000),
                    ...config
                };
            }
        }),
        vscode.debug.registerDebugAdapterDescriptorFactory(type, {
            createDebugAdapterDescriptor() {
                return new vscode.DebugAdapterExecutable(getPython(), [
                    '-u', path.join(context.extensionPath, 'python', 'debug_adapter.py')
                ]);
            }
        }),
        vscode.commands.registerCommand('algocompiler.debug', async () => {
            const doc = vscode.window.activeTextEditor?.document;
            if (!doc || doc.languageId !== 'algo' || doc.isUntitled) {
                void vscode.window.showWarningMessage('Enregistrez votre fichier .algo avant le débogage.');
                return;
            }
            if (doc.isDirty && !(await doc.save())) { return; }
            return vscode.debug.startDebugging(vscode.workspace.getWorkspaceFolder(doc.uri), defaults(doc.fileName));
        }),
        vscode.debug.onDidReceiveDebugSessionCustomEvent(async ({session, event, body}) => {
            if (session.type !== type) { return; }
            if (event === 'algoMemory') {
                owner = session.id;
                memory.update(body);
            } else if (event === 'algoInput') {
                const source = new vscode.CancellationTokenSource();
                inputs.set(session.id, source);
                try {
                    const value = await vscode.window.showInputBox({
                        title: 'AlgoCompiler · Lire()', prompt: body.prompt, ignoreFocusOut: true
                    }, source.token);
                    if (source.token.isCancellationRequested) { return; }
                    if (value === undefined) {
                        await vscode.debug.stopDebugging(session);
                    } else {
                        await session.customRequest('algoInput', {value});
                    }
                } finally {
                    if (inputs.get(session.id) === source) { inputs.delete(session.id); }
                    source.dispose();
                }
            }
        }),
        vscode.debug.onDidTerminateDebugSession(session => {
            inputs.get(session.id)?.cancel();
            if (session.id === owner) { memory.update(); owner = undefined; }
        })
    );
}
