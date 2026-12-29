import * as vscode from 'vscode';
import * as fs from 'fs';
import * as path from 'path';
import { execFile } from 'child_process';
import { promisify } from 'util';

interface Example { title: string; path: string; topic?: number }
interface Chapter { title: string; icon: string; examples: Example[] }
interface Folder { id: string; title: string; icon: string; count: number; children: Entry[] }
type Entry = Example | Folder;

const coreCount = 10;
const chapterNumber = (n: number) => String(n).padStart(2, '0');

export class CourseTree implements vscode.TreeDataProvider<Entry> {
    readonly chapters: Chapter[];
    readonly examples = new Map<string, Example>();
    private readonly roots: Folder[];

    constructor(readonly root: string) {
        this.chapters = JSON.parse(fs.readFileSync(path.join(root, 'catalog.json'), 'utf8'));
        const folders = this.chapters.map((chapter, index): Folder => {
            const groups = new Map<number, Folder>();
            for (const ex of chapter.examples) {
                if (!/^\w+\/\w+\.algo$/.test(ex.path)) { throw new Error('Chemin d’exemple invalide.'); }
                this.examples.set(ex.path, ex);
                if (ex.topic !== undefined) {
                    if (!groups.has(ex.topic)) {
                        groups.set(ex.topic, {
                            id: 'topic-' + ex.topic, title: this.topicTitle(ex.topic),
                            icon: 'folder', count: 0, children: []
                        });
                    }
                    const group = groups.get(ex.topic)!;
                    group.children.push(ex);
                    group.count++;
                }
            }
            return {
                id: 'chapter-' + chapterNumber(index + 1), title: chapterNumber(index + 1) + '  ' + chapter.title,
                icon: chapter.icon, count: chapter.examples.length,
                children: groups.size ? Array.from(groups.values()) : chapter.examples
            };
        });
        this.roots = folders.slice(0, coreCount);
        const more = folders.slice(coreCount);
        if (more.length) {
            this.roots.push({ id: 'advanced', title: 'Approfondissements', icon: 'library',
                count: more.length, children: more });
        }
    }

    topicTitle(topic: number): string {
        const label = topic === coreCount ? 'Révision générale' : this.chapters[topic - 1].title;
        return chapterNumber(topic) + '  ' + label;
    }

    getChildren(item?: Entry): Entry[] {
        return !item ? this.roots : 'children' in item ? item.children : [];
    }

    getTreeItem(entry: Entry): vscode.TreeItem {
        if ('children' in entry) {
            const item = new vscode.TreeItem(entry.title, vscode.TreeItemCollapsibleState.Collapsed);
            item.id = entry.id;
            item.iconPath = new vscode.ThemeIcon(entry.icon);
            item.description = String(entry.count);
            return item;
        }
        const item = new vscode.TreeItem(entry.title);
        item.id = entry.path;
        item.iconPath = new vscode.ThemeIcon(entry.topic ? 'edit' : entry.path.includes('/00_') ? 'book' : 'file-code');
        item.tooltip = entry.path.split('/')[1] + ' · Ouvrir ma copie de travail';
        item.command = { command: 'algocompiler.openExample', title: 'Ouvrir', arguments: [entry.path] };
        return item;
    }
}

// Skip quoted text and both kinds of comments, as in the Algo lexer.
export function blankOffsets(text: string): {start: number; end: number}[] {
    const tokens = /"[^"]*"|'[^']*'|\/\/[^\n]*|#(?!\d)[^\n]*|[a-zA-Z_éÉ][a-zA-Z_0-9éÉ]*/g;
    const blanks = [];
    for (const match of text.matchAll(tokens)) {
        if (/^__\d+__$/.test(match[0])) {
            blanks.push({ start: match.index!, end: match.index! + match[0].length });
        }
    }
    return blanks;
}

function selectBlank(editor: vscode.TextEditor, first = false): void {
    const doc = editor.document;
    const blanks = blankOffsets(doc.getText());
    if (!blanks.length) {
        if (!first) { void vscode.window.showInformationMessage('Toutes les zones sont remplies. Vérifiez le résultat du programme.'); }
        return;
    }
    const from = first ? 0 : doc.offsetAt(editor.selection.end);
    const next = blanks.find(b => b.start >= from) || blanks[0];
    editor.selection = new vscode.Selection(doc.positionAt(next.start), doc.positionAt(next.end));
    editor.revealRange(editor.selection, vscode.TextEditorRevealType.InCenterIfOutsideViewport);
}

export function registerExamples(context: vscode.ExtensionContext, python: () => string): void {
    const course = new CourseTree(context.asAbsolutePath('examples'));
    const scheme = 'algocompiler-bin';
    const previews = new Map<string,string>();
    const execute = promisify(execFile);
    context.subscriptions.push(
        vscode.window.registerTreeDataProvider('algocompiler.examples', course),
        vscode.commands.registerCommand('algocompiler.nextBlank', () => {
            const editor = vscode.window.activeTextEditor;
            if (editor?.document.languageId === 'algo') { selectBlank(editor); }
        }),
        vscode.commands.registerCommand('algocompiler.openExample', async (id?: string) => {
            if (!id) {
                const items = course.chapters.flatMap((ch, i) => ch.examples.map(ex => ({
                    label: ex.title, detail: ex.path, path: ex.path,
                    description: ex.topic ? 'Exercice · ' + course.topicTitle(ex.topic) : chapterNumber(i + 1) + ' · ' + ch.title
                })));
                const picked = await vscode.window.showQuickPick(items, {
                    title: 'Cours et exercices AlgoCompiler', matchOnDescription: true, matchOnDetail: true,
                    placeHolder: 'Rechercher un chapitre ou un exercice'
                });
                id = picked?.path;
            }
            if (!id || !course.examples.has(id)) { return; }
            // Each learner keeps a writable copy across sessions and extension updates.
            // Keep saved 1.4 file lessons intact while offering the revised opening syntax.
            const folder = id.startsWith('Fichiers/') ? 'TP/1.5' : 'TP';
            const dest = path.join(context.globalStorageUri.fsPath, folder, id);
            await fs.promises.mkdir(path.dirname(dest), { recursive: true });
            try {
                await fs.promises.copyFile(path.join(course.root, id), dest, fs.constants.COPYFILE_EXCL);
            } catch (error) {
                if ((error as NodeJS.ErrnoException).code !== 'EEXIST') { throw error; }
            }
            const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(dest));
            const editor = await vscode.window.showTextDocument(doc, { preview: false });
            if (course.examples.get(id)?.topic) { selectBlank(editor, true); }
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

