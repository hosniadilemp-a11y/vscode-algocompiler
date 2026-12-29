import * as vscode from 'vscode';

// Only leading indentation changes. Text in strings and comments is preserved.
export function formattedLines(lines: string[], indent: string): string[] {
    let level = 0;
    let inDeclarations = false;
    return lines.map(line => {
        const body = line.trimStart();
        if (!body) { return ''; }
        const code = body.replace(/"[^"]*"|'[^']*'|\/\/.*|#(?!\d).*/g, '').trim();
        const section = /^(?:Var|Const|Type|Algorithme|Fonction|Procedure|Debut)\b/i.test(code);
        const closing = /^(?:Fin(?:Si|Pour|TantQue)?|Fsi|Sinon|Jusqua)\b/i.test(code);
        if (inDeclarations && (section || closing)) {
            level = Math.max(0, level - 1);
            inDeclarations = false;
        }
        if (closing) { level = Math.max(0, level - 1); }
        const result = indent.repeat(level) + body;
        if (/^(?:Var|Const)\b/i.test(code) || /^Type\s+\w+\s*=\s*Enregistrement\s*$/i.test(code)) {
            inDeclarations = true;
            level++;
        } else if (/^(?:Debut|Sinon|Repeter)\s*$/i.test(code) ||
                   /^(?:Si|Pour|Tant\s*Que)\b.*\b(?:Alors|Faire)$/i.test(code)) {
            level++;
        }
        return result;
    });
}

export function registerEditing(context: vscode.ExtensionContext): void {
    context.subscriptions.push(vscode.languages.registerDocumentFormattingEditProvider('algo', {
        provideDocumentFormattingEdits(document, options) {
            const lines = document.getText().split(/\r?\n/);
            const indent = options.insertSpaces ? ' '.repeat(options.tabSize) : '\t';
            const result: vscode.TextEdit[] = [];
            formattedLines(lines, indent).forEach((line, i) => {
                if (line !== lines[i]) {
                    result.push(vscode.TextEdit.replace(document.lineAt(i).range, line));
                }
            });
            return result;
        }
    }), vscode.languages.registerCodeActionsProvider('algo', {
        provideCodeActions(document, _range, actionContext) {
            return actionContext.diagnostics.flatMap(d => {
                if (d.source !== 'AlgoCompiler') { return []; }
                const current = document.getText(d.range);
                const spelling = /^.*« ([\wéÉ]+) ».*Vouliez-vous écrire « ([\wéÉ]+) »/.exec(d.message);
                const assignment = d.code === 'E2.affectation' && current === '=';
                if (assignment || (spelling && spelling[1] === current)) {
                    const value = assignment ? ':=' : spelling![2];
                    const action = new vscode.CodeAction('Remplacer « ' + current + ' » par « ' + value + ' »',
                        vscode.CodeActionKind.QuickFix);
                    action.diagnostics = [d];
                    action.isPreferred = assignment;
                    action.edit = new vscode.WorkspaceEdit();
                    action.edit.replace(document.uri, d.range, value);
                    return [action];
                }
                if (d.code !== 'E2.semicolon') { return []; }
                const position = d.range.end;
                if (document.lineAt(position.line).text.slice(0, position.character).endsWith(';')) { return []; }
                const action = new vscode.CodeAction('Ajouter le point-virgule manquant', vscode.CodeActionKind.QuickFix);
                action.diagnostics = [d];
                action.isPreferred = true;
                action.edit = new vscode.WorkspaceEdit();
                action.edit.insert(document.uri, position, ';');
                return [action];
            });
        }
    }, { providedCodeActionKinds: [vscode.CodeActionKind.QuickFix] }));
}
