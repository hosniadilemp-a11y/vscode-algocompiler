import * as vscode from 'vscode';
import * as fs from 'fs';
import * as path from 'path';
import { execFile } from 'child_process';
import { promisify } from 'util';

interface Example { title: string; path: string }
interface Chapter { title: string; icon: string; examples: Example[] }
type Entry = Example | Chapter;

export class CourseTree implements vscode.TreeDataProvider<Entry> {
    readonly chapters: Chapter[];
    readonly examples = new Map<string, Example>();

    constructor(readonly root: string) {
        this.chapters = JSON.parse(fs.readFileSync(path.join(root, 'catalog.json'), 'utf8'));
        for (const chapter of this.chapters) {
            for (const ex of chapter.examples) {
                if (!/^[\w]+\/[\w]+\.algo$/.test(ex.path)) { throw new Error('Chemin d’exemple invalide.'); }
                this.examples.set(ex.path, ex);
            }
        }
    }
    getChildren(item?: Entry): Entry[] {
        return !item ? this.chapters : 'examples' in item ? item.examples : [];
    }
    getTreeItem(entry: Entry): vscode.TreeItem {
        if ('examples' in entry) {
            const num = String(this.chapters.indexOf(entry) + 1).padStart(2, '0');
            const item = new vscode.TreeItem(num + '  ' + entry.title, vscode.TreeItemCollapsibleState.Collapsed);
            item.id = 'chapter-' + num;
            item.iconPath = new vscode.ThemeIcon(entry.icon);
            item.description = String(entry.examples.length);
            item.tooltip = 'Chapitre ' + num + ' · ' + entry.examples.length + ' exemples';
            return item;
        }
        const item = new vscode.TreeItem(entry.title);
        item.id = entry.path;
        item.iconPath = new vscode.ThemeIcon(entry.path.includes('/00_') ? 'book' : 'file-code');
        item.tooltip = entry.path.split('/')[1] + ' · Ouvrir ma copie de travail';
        item.command = { command: 'algocompiler.openExample', title: 'Ouvrir', arguments: [entry.path] };
        return item;
    }
}

export function registerExamples(context: vscode.ExtensionContext, python: () => string): void {
    const course = new CourseTree(context.asAbsolutePath('examples'));
    const scheme = 'algocompiler-bin';
    const previews = new Map<string,string>();
    const execute = promisify(execFile);
    context.subscriptions.push(
        vscode.window.registerTreeDataProvider('algocompiler.examples', course),
        vscode.commands.registerCommand('algocompiler.openExample', async (id?: string) => {
            if (!id) {
                const items = course.chapters.flatMap((ch, i) => ch.examples.map(ex => ({
                    label: ex.title, description: (i + 1) + ' · ' + ch.title, detail: ex.path, path: ex.path
                })));
                const picked = await vscode.window.showQuickPick(items, {
                    title: 'Exemples AlgoCompiler', matchOnDescription: true, matchOnDetail: true,
                    placeHolder: 'Rechercher un chapitre ou un exercice'
                });
                id = picked?.path;
            }
            if (!id || !course.examples.has(id)) { return; }
            // Each learner keeps a writable copy across sessions and extension updates.
            const dest = path.join(context.globalStorageUri.fsPath, 'TP', id);
            await fs.promises.mkdir(path.dirname(dest), { recursive: true });
            try {
                await fs.promises.copyFile(path.join(course.root, id), dest, fs.constants.COPYFILE_EXCL);
            } catch (error) {
                if ((error as NodeJS.ErrnoException).code !== 'EEXIST') { throw error; }
            }
            const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(dest));
            await vscode.window.showTextDocument(doc, { preview: false });
            return doc.uri;
        }),
        vscode.workspace.registerTextDocumentContentProvider(scheme, {
            provideTextDocumentContent: uri => previews.get(uri.toString()) || ''
        }),
        vscode.workspace.onDidCloseTextDocument(doc => {
            if (doc.uri.scheme === scheme) { previews.delete(doc.uri.toString()); }
        }),
        vscode.commands.registerCommand('algocompiler.inspectBinary', async (uri?: vscode.Uri) => {
            if (!uri) {
                const current = vscode.window.activeTextEditor?.document.uri;
                const files = await vscode.window.showOpenDialog({
                    canSelectMany: false, filters: { 'Fichiers AlgoCompiler': ['bin'] },
                    title: 'Inspecter un fichier binaire',
                    defaultUri: current?.scheme === 'file' ? vscode.Uri.file(path.dirname(current.fsPath)) : undefined
                });
                uri = files?.[0];
            }
            if (!uri || uri.scheme !== 'file' || !/\.bin$/i.test(uri.fsPath)) { return; }
            try {
                const { stdout } = await execute(python(), [context.asAbsolutePath('python/compiler_cli.py'),
                    '--inspect-bin', uri.fsPath], { encoding: 'utf8', timeout: 8000, maxBuffer: 1024 * 1024, windowsHide: true });
                const preview = vscode.Uri.from({ scheme, path: '/' + path.basename(uri.fsPath) + '.txt', query: String(Date.now()) });
                previews.set(preview.toString(), stdout);
                const doc = await vscode.workspace.openTextDocument(preview);
                await vscode.window.showTextDocument(doc, { viewColumn: vscode.ViewColumn.Beside, preserveFocus: false });
                return preview;
            } catch (err) {
                const detail = (err as {stderr?: string}).stderr?.trim() || 'Vérifiez Python et le fichier choisi.';
                void vscode.window.showErrorMessage('Lecture du fichier impossible. ' + detail.slice(0, 400));
            }
        })
    );
}

