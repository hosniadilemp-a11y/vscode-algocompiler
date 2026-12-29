import { registerExamples } from './examples';
import { registerDebugger } from './debug';
import { registerEditing } from './editor';
import * as cp from 'child_process';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import * as vscode from 'vscode';
import { AlgoCompletionProvider, AlgoHoverProvider, AlgoNavigation, AlgoSignatureProvider } from './completion';
import { AlgoVariablesViewProvider, VariablesMap } from './variablesView';

interface CompilerError {
    code?: string;
    line: number;
    column: number;
    type: string;
    message: string;
}

interface CheckResult {
    success: boolean;
    errors: CompilerError[];
    variables?: VariablesMap;
}

interface TraceEvent {
    type: 'start' | 'step' | 'done' | 'error';
    file?: string;
    index?: number;
    variables?: VariablesMap;
    waitingInput?: boolean;
    message?: string;
}

let algoTerminal: vscode.Terminal | undefined;
let diagnosticCollection: vscode.DiagnosticCollection;
let variablesProvider: AlgoVariablesViewProvider | undefined;
let lastActiveAlgoDocument: vscode.TextDocument | undefined;
let tracePollTimer: NodeJS.Timeout | undefined;
let activeTraceFilePath: string | undefined;
let traceByteOffset = 0;
let tracePartialBuf = Buffer.alloc(0);

const debounceTimers = new Map<string, NodeJS.Timeout>();

function getPythonCommand(): string {
    const cfg = vscode.workspace.getConfiguration('algocompiler');
    const custom = (cfg.get<string>('pythonPath') || '').trim();
    if (custom) {
        return custom;
    }
    return process.platform === 'win32' ? 'python' : 'python3';
}

function getCompilerCliPath(context: vscode.ExtensionContext): string {
    return path.join(context.extensionPath, 'python', 'compiler_cli.py');
}

function stopTraceWatcher(cleanupFile = true): void {
    if (tracePollTimer) {
        clearInterval(tracePollTimer);
        tracePollTimer = undefined;
    }
    if (cleanupFile && activeTraceFilePath) {
        try {
            if (fs.existsSync(activeTraceFilePath)) {
                fs.unlinkSync(activeTraceFilePath);
            }
        } catch {
            // ignore temp file cleanup errors
        }
        activeTraceFilePath = undefined;
    }
    traceByteOffset = 0;
    tracePartialBuf = Buffer.alloc(0);
}

function processTraceLine(line: string): boolean {
    const trimmed = line.trim();
    if (!trimmed || !variablesProvider) {
        return false;
    }
    let evt: TraceEvent;
    try {
        evt = JSON.parse(trimmed) as TraceEvent;
    } catch {
        return false;
    }

    if (evt.type === 'step' && evt.variables) {
        variablesProvider.pushTraceStep(evt.variables, Boolean(evt.waitingInput));
        return false;
    }
    if (evt.type === 'done') {
        variablesProvider.finishRun(evt.variables || {});
        return true;
    }
    if (evt.type === 'error') {
        variablesProvider.failRun(evt.message || 'Erreur lors de l’exécution.', evt.variables);
        return true;
    }
    return false;
}

function pollTraceFile(): void {
    if (!activeTraceFilePath) {
        return;
    }
    let fd: number | undefined;
    try {
        if (!fs.existsSync(activeTraceFilePath)) {
            return;
        }
        const stat = fs.statSync(activeTraceFilePath);
        if (stat.size <= traceByteOffset) {
            return;
        }
        const toRead = stat.size - traceByteOffset;
        const chunk = Buffer.allocUnsafe(toRead);
        fd = fs.openSync(activeTraceFilePath, 'r');
        const bytesRead = fs.readSync(fd, chunk, 0, toRead, traceByteOffset);
        fs.closeSync(fd);
        fd = undefined;

        if (bytesRead <= 0) {
            return;
        }
        traceByteOffset += bytesRead;

        const combined = Buffer.concat([tracePartialBuf, chunk.subarray(0, bytesRead)]);
        let lineStart = 0;
        let finished = false;

        for (let i = 0; i < combined.length; i++) {
            if (combined[i] === 0x0a) {
                const lineStr = combined.subarray(lineStart, i).toString('utf8');
                if (processTraceLine(lineStr)) {
                    finished = true;
                }
                lineStart = i + 1;
            }
        }

        tracePartialBuf = combined.subarray(lineStart);
        if (finished) {
            stopTraceWatcher(true);
        }
    } catch {
        if (fd !== undefined) {
            try {
                fs.closeSync(fd);
            } catch {
                // ignore
            }
        }
    }
}

function startTraceWatcher(traceFilePath: string): void {
    stopTraceWatcher(true);
    activeTraceFilePath = traceFilePath;
    traceByteOffset = 0;
    tracePartialBuf = Buffer.alloc(0);
    tracePollTimer = setInterval(pollTraceFile, 120);
}

function runCompilerCheck(
    context: vscode.ExtensionContext,
    sourceText: string
): Promise<CheckResult> {
    return new Promise((resolve) => {
        const pythonCmd = getPythonCommand();
        const cliPath = getCompilerCliPath(context);
        const cfg = vscode.workspace.getConfiguration('algocompiler');
        const timeoutMs = cfg.get<number>('compileTimeoutMs', 5000);

        const proc = cp.spawn(pythonCmd, [cliPath, '--check', '-'], {
            stdio: ['pipe', 'pipe', 'pipe'],
            windowsHide: true,
        });

        let stdout = '';
        let stderr = '';
        let finished = false;

        const timer = setTimeout(() => {
            if (!finished) {
                finished = true;
                try {
                    proc.kill();
                } catch {
                    // ignore
                }
                resolve({
                    success: false,
                    errors: [
                        {
                            line: 1,
                            column: 0,
                            type: 'Timeout',
                            message: `La vérification a dépassé ${timeoutMs} ms.`,
                        },
                    ],
                });
            }
        }, timeoutMs);

        proc.stdout.setEncoding('utf8').on('data', (chunk) => {
            stdout += chunk;
        });
        proc.stderr.setEncoding('utf8').on('data', (chunk) => {
            stderr += chunk;
        });

        proc.on('error', (err) => {
            clearTimeout(timer);
            if (!finished) {
                finished = true;
                resolve({
                    success: false,
                    errors: [
                        {
                            line: 1,
                            column: 0,
                            type: 'Python introuvable',
                            message: `Impossible de lancer "${pythonCmd}" (${err.message}). Configurez algocompiler.pythonPath.`,
                        },
                    ],
                });
            }
        });

        proc.on('close', () => {
            clearTimeout(timer);
            if (finished) {
                return;
            }
            finished = true;
            try {
                const parsed = JSON.parse(stdout.trim()) as CheckResult;
                resolve(parsed);
            } catch {
                resolve({
                    success: false,
                    errors: [
                        {
                            line: 1,
                            column: 0,
                            type: 'Erreur interne',
                            message: stderr.trim() || stdout.trim() || 'Réponse invalide du compilateur.',
                        },
                    ],
                });
            }
        });

        proc.stdin.on('error', () => { /* handled by process close/error */ });
        proc.stdin.write(sourceText, 'utf8');
        proc.stdin.end();
    });
}

// Opening, activating and saving a document can occur within one compiler run.
const pending = new WeakMap<vscode.TextDocument, {version: number; check: Promise<CheckResult>}>();

async function checkDocument(
    context: vscode.ExtensionContext,
    document: vscode.TextDocument,
    forceInspectorReset = false
): Promise<CheckResult | undefined> {
    if (document.languageId !== 'algo') {
        return undefined;
    }

    const version = document.version;
    const key = document.uri.toString();
    clearTimeout(debounceTimers.get(key));
    debounceTimers.delete(key);
    let job = pending.get(document);
    if (!job || job.version !== version) {
        job = {version, check: runCompilerCheck(context, document.getText())};
        pending.set(document, job);
    }
    const result = await job.check;
    if (pending.get(document) === job) { pending.delete(document); }
    if (document.isClosed || document.version !== version) { return undefined; }
    const diagnostics: vscode.Diagnostic[] = [];

    for (const err of result.errors || []) {
        const lineIndex = Math.max(0, Math.min(document.lineCount - 1, (err.line || 1) - 1));
        const lineObj = document.lineAt(lineIndex);
        // PLY reports 1-based Unicode code points. VS Code uses 0-based UTF-16.
        const offset = err.column ? Array.from(lineObj.text).slice(0, err.column - 1).join('').length
                                   : lineObj.firstNonWhitespaceCharacterIndex;
        const missing = err.code === 'E2.semicolon';
        const startChar = missing ? Math.max(0, offset - 1) : offset;
        const endChar = missing ? offset : Math.min(lineObj.text.length, offset +
            (lineObj.text.slice(offset).match(/^[\wéÉ]+/)?.[0].length || 1));
        const range = new vscode.Range(lineIndex, startChar, lineIndex, endChar);

        const diag = new vscode.Diagnostic(
            range,
            `[${err.type}] ${err.message}`,
            vscode.DiagnosticSeverity.Error
        );
        diag.source = 'AlgoCompiler';
        if (err.code) { diag.code = err.code; }
        diagnostics.push(diag);
    }

    diagnosticCollection.set(document.uri, diagnostics);

    const activeDoc = vscode.window.activeTextEditor?.document;
    if (
        variablesProvider &&
        (activeDoc === document || (!activeDoc && lastActiveAlgoDocument === document))
    ) {
        const displayName = path.basename(document.fileName || 'programme.algo');
        variablesProvider.setStaticVariables(
            displayName,
            result.variables || {},
            diagnostics.length > 0,
            forceInspectorReset
        );
    }

    return result;
}

function scheduleCheck(context: vscode.ExtensionContext, document: vscode.TextDocument): void {
    if (document.languageId !== 'algo') { return; }
    const cfg = vscode.workspace.getConfiguration('algocompiler');
    if (!cfg.get<boolean>('checkOnType', true)) {
        return;
    }
    const key = document.uri.toString();
    const existing = debounceTimers.get(key);
    if (existing) {
        clearTimeout(existing);
    }
    const handle = setTimeout(() => {
        debounceTimers.delete(key);
        void checkDocument(context, document, true);
    }, 450);
    debounceTimers.set(key, handle);
}

function getTargetAlgoEditor(): vscode.TextEditor | undefined {
    const active = vscode.window.activeTextEditor;
    if (active && active.document.languageId === 'algo') {
        return active;
    }
    if (lastActiveAlgoDocument && !lastActiveAlgoDocument.isClosed) {
        return vscode.window.visibleTextEditors.find(
            (ed) => ed.document.uri.toString() === lastActiveAlgoDocument?.uri.toString()
        );
    }
    return undefined;
}

async function runCurrentAlgo(context: vscode.ExtensionContext): Promise<void> {
    const editor = getTargetAlgoEditor();
    const doc = editor?.document || (lastActiveAlgoDocument && !lastActiveAlgoDocument.isClosed ? lastActiveAlgoDocument : undefined);
    if (!doc || doc.languageId !== 'algo') {
        vscode.window.showWarningMessage('Ouvrez un fichier .algo pour l’exécuter avec AlgoCompiler.');
        return;
    }

    if (variablesProvider?.isRunning()) {
        algoTerminal?.show();
        vscode.window.showWarningMessage('Une exécution est en cours. Arrêtez-la avec Ctrl+C avant de relancer.');
        return;
    }
    if (doc.isUntitled) {
        vscode.window.showWarningMessage('Enregistrez d’abord votre fichier (.algo) avant de l’exécuter.');
        await vscode.commands.executeCommand('workbench.action.files.save');
        if (doc.isUntitled) {
            return;
        }
    } else if (doc.isDirty && !(await doc.save())) {
        return;
    }

    if (!vscode.workspace.isTrusted) { return; }
    const pythonCmd = getPythonCommand();
    const cliPath = getCompilerCliPath(context);
    const filePath = doc.fileName;
    const fileName = path.basename(filePath);
    const traceFile = path.join(
        os.tmpdir(),
        `algocompiler-trace-${Date.now()}-${Math.random().toString(36).slice(2, 8)}.jsonl`
    );

    if (variablesProvider) {
        variablesProvider.startRun(fileName);
    }
    startTraceWatcher(traceFile);

    const seed = vscode.workspace.getConfiguration('algocompiler').get<number>('initializationSeed', -1);
    const seedArgs = seed >= 0 ? ['--seed', String(seed)] : [];
    const maxSteps = vscode.workspace.getConfiguration('algocompiler').get<number>('maxSteps', 1000000);
    // Pass arguments directly to Python for consistent quoting and interactive Lire().
    algoTerminal?.dispose();
    algoTerminal = vscode.window.createTerminal({
        name: 'AlgoCompiler',
        cwd: path.dirname(filePath),
        shellPath: pythonCmd,
        shellArgs: ['-u', cliPath, '--run', filePath, '--trace-out', traceFile, '--max-steps', String(maxSteps), ...seedArgs, '--keep-open'],
        isTransient: true,
        message: 'AlgoCompiler · Ctrl+C pour interrompre',
    });
    algoTerminal.show(true);
}

async function showGeneratedPython(context: vscode.ExtensionContext): Promise<void> {
    const editor = vscode.window.activeTextEditor;
    if (!editor || editor.document.languageId !== 'algo') {
        vscode.window.showWarningMessage('Ouvrez un fichier .algo pour voir le code Python généré.');
        return;
    }

    const pythonCmd = getPythonCommand();
    const cliPath = getCompilerCliPath(context);
    const sourceText = editor.document.getText();

    const proc = cp.spawn(pythonCmd, [cliPath, '--transpile', '-'], {
        stdio: ['pipe', 'pipe', 'pipe'],
        windowsHide: true,
    });

    let stdout = '';
    let stderr = '';

    proc.stdout.setEncoding('utf8').on('data', (chunk) => {
        stdout += chunk;
    });
    proc.stderr.setEncoding('utf8').on('data', (chunk) => {
        stderr += chunk;
    });

    let failed = false;
    proc.on('error', () => {
        failed = true;
        vscode.window.showErrorMessage('Python introuvable. Vérifiez algocompiler.pythonPath.');
    });
    proc.on('close', async (code) => {
        if (failed) { return; }
        if (code !== 0) {
            vscode.window.showErrorMessage(`Compilation échouée : ${stderr.trim() || 'Vérifiez vos erreurs.'}`);
            void checkDocument(context, editor.document);
            return;
        }
        const doc = await vscode.workspace.openTextDocument({
            language: 'python',
            content: `# Code Python généré par AlgoCompiler\n\n${stdout}`,
        });
        await vscode.window.showTextDocument(doc, {
            viewColumn: vscode.ViewColumn.Beside,
            preview: true,
        });
    });

    proc.stdin.on('error', () => { /* handled by process close/error */ });
    proc.stdin.write(sourceText, 'utf8');
    proc.stdin.end();
}

export function activate(context: vscode.ExtensionContext): void {
    registerEditing(context);
    registerDebugger(context, getPythonCommand);
    registerExamples(context, getPythonCommand);
    diagnosticCollection = vscode.languages.createDiagnosticCollection('algocompiler');
    context.subscriptions.push(diagnosticCollection);

    variablesProvider = new AlgoVariablesViewProvider({
        onRun: () => {
            void runCurrentAlgo(context);
        },
        onReset: () => {
            const targetDoc =
                (vscode.window.activeTextEditor?.document.languageId === 'algo'
                    ? vscode.window.activeTextEditor.document
                    : undefined) || lastActiveAlgoDocument;
            if (targetDoc && !targetDoc.isClosed && targetDoc.languageId === 'algo') {
                void checkDocument(context, targetDoc, true);
            } else {
                variablesProvider?.clear();
            }
        },
    });

    context.subscriptions.push(
        vscode.window.registerWebviewViewProvider(
            AlgoVariablesViewProvider.viewType,
            variablesProvider,
            { webviewOptions: { retainContextWhenHidden: true } }
        )
    );

    const navigation = new AlgoNavigation();
    context.subscriptions.push(
        vscode.languages.registerCompletionItemProvider(
            { language: 'algo' },
            new AlgoCompletionProvider(),
            '.', '>', ':', '(', ','
        ),
        vscode.languages.registerSignatureHelpProvider('algo', new AlgoSignatureProvider(), '(', ','),
        vscode.languages.registerDefinitionProvider('algo', navigation),
        vscode.languages.registerReferenceProvider('algo', navigation),
        vscode.languages.registerDocumentSymbolProvider('algo', navigation),
        vscode.languages.registerHoverProvider('algo', new AlgoHoverProvider())
    );

    // Commands
    context.subscriptions.push(
        vscode.commands.registerCommand('algocompiler.run', () => runCurrentAlgo(context)),
        vscode.commands.registerCommand('algocompiler.check', async () => {
            const editor = vscode.window.activeTextEditor;
            if (!editor || editor.document.languageId !== 'algo') {
                vscode.window.showWarningMessage('Ouvrez un fichier .algo pour vérifier la syntaxe.');
                return;
            }
            const res = await checkDocument(context, editor.document);
            if (res && res.success) {
                vscode.window.showInformationMessage('AlgoCompiler : Aucune erreur détectée !');
            } else if (res) {
                vscode.window.showWarningMessage(
                    `AlgoCompiler : ${res.errors.length} erreur(s) détectée(s).`
                );
            }
        }),
        vscode.commands.registerCommand('algocompiler.showPython', () => showGeneratedPython(context))
    );

    // Live diagnostics & inspector lifecycle
    context.subscriptions.push(
        vscode.workspace.onDidOpenTextDocument((doc) => {
            if (doc.languageId === 'algo') {
                lastActiveAlgoDocument = doc;
                void checkDocument(context, doc);
            }
        }),
        vscode.workspace.onDidSaveTextDocument((doc) => void checkDocument(context, doc)),
        vscode.workspace.onDidChangeTextDocument((event) => scheduleCheck(context, event.document)),
        vscode.workspace.onDidCloseTextDocument((doc) => {
            const key = doc.uri.toString();
            clearTimeout(debounceTimers.get(key));
            debounceTimers.delete(key);
            diagnosticCollection.delete(doc.uri);
            if (lastActiveAlgoDocument === doc) {
                lastActiveAlgoDocument = undefined;
                if (!variablesProvider?.isRunning()) {
                    variablesProvider?.clear();
                }
            }
        }),
        vscode.window.onDidChangeActiveTextEditor((editor) => {
            if (editor && editor.document.languageId === 'algo') {
                lastActiveAlgoDocument = editor.document;
                void checkDocument(context, editor.document);
            }
        }),
        vscode.window.onDidCloseTerminal((term) => {
            if (term === algoTerminal) {
                algoTerminal = undefined;
                pollTraceFile();
                if (variablesProvider?.isRunning()) {
                    variablesProvider.failRun('Terminal AlgoCompiler fermé.');
                }
                stopTraceWatcher(true);
            }
        })
    );

    // Check any already-open .algo documents on startup
    if (vscode.window.activeTextEditor?.document.languageId === 'algo') {
        lastActiveAlgoDocument = vscode.window.activeTextEditor.document;
    }
    for (const doc of vscode.workspace.textDocuments) {
        if (doc.languageId === 'algo') {
            if (!lastActiveAlgoDocument) {
                lastActiveAlgoDocument = doc;
            }
            void checkDocument(context, doc);
        }
    }
}

export function deactivate(): void {
    stopTraceWatcher(true);
    for (const timer of debounceTimers.values()) {
        clearTimeout(timer);
    }
    debounceTimers.clear();
}
