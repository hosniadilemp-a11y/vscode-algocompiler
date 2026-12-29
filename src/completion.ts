import * as vscode from 'vscode';

import { describe, LanguageModel, modelFor, SymbolInfo } from './language';

const KEYWORD_DOCS: Record<string, string> = {
    algorithme: 'Déclare le nom du programme principal.\n\n```algo\nAlgorithme MonProgramme;\n```',
    var: 'Début de la section de déclaration des variables.',
    const: 'Début de la section de déclaration des constantes.',
    type: 'Déclare un type personnalisé (`Enregistrement`).',
    enregistrement: 'Définit une structure regroupant plusieurs champs nommés.',
    debut: 'Début du bloc d’instructions.',
    fin: 'Fin d’un bloc (`Fin.` pour l’algorithme principal, `Fin;` pour une fonction, procédure ou enregistrement).',
    si: 'Structure conditionnelle.\n\n```algo\nSi condition Alors\n    ...\nFsi\n```',
    alors: 'Introduit le bloc exécuté lorsque la condition du `Si` est vraie.',
    sinon: 'Introduit le bloc exécuté lorsque la condition du `Si` est fausse.',
    fsi: 'Ferme un bloc conditionnel `Si ... Alors`.',
    finsi: 'Ferme un bloc conditionnel `Si ... Alors`.',
    pour: 'Boucle bornée.\n\n```algo\nPour i := 0 a N - 1 Faire\n    ...\nFinPour\n```',
    faire: 'Introduit le corps d’une boucle `Pour` ou `TantQue`.',
    finpour: 'Ferme une boucle `Pour`.',
    tantque: 'Boucle conditionnelle pré-testée.\n\n```algo\nTantQue condition Faire\n    ...\nFinTantQue\n```',
    fintantque: 'Ferme une boucle `TantQue`.',
    repeter: 'Boucle post-testée exécutée au moins une fois (`Repeter ... Jusqua (condition);`).',
    jusqua: 'Condition d’arrêt d’une boucle `Repeter`.',
    fonction: 'Déclare un sous-programme retournant une valeur.',
    procedure: 'Déclare un sous-programme sans valeur de retour.',
    retourner: 'Renvoie une valeur depuis une `Fonction`.',
    entier: 'Type primitif entier (ex: `-5`, `0`, `42`).',
    reel: 'Type primitif nombre réel à virgule flottante (ex: `3.14`).',
    chaine: 'Type primitif chaîne de caractères (ex: `"Bonjour"`).',
    booleen: 'Type primitif booléen (`Vrai` ou `Faux`).',
    caractere: 'Type primitif caractère unique (ex: `\'A\'`).',
    vrai: 'Constante booléenne vraie.',
    faux: 'Constante booléenne fausse.',
    nil: 'Pointeur nul (ne pointe vers aucune adresse mémoire).',
    mod: 'Opérateur modulo (reste de la division entière).',
    div: 'Opérateur division entière.',
    et: 'Opérateur logique ET (conjonction).',
    ou: 'Opérateur logique OU (disjonction).',
    non: 'Opérateur logique NON (négation).',
    ouvrir: 'Ouvre un fichier binaire. `f := Ouvrir("notes.bin", Lecture);`',
    fermer: 'Valide les écritures puis ferme le fichier.',
    fichier: 'Suite de valeurs. `f : Fichier de Entier;` ou `f : Fichier;` pour mélanger les types.',
    pointer: 'Décalage relatif en octets. `Pointer(f, -Taille(Etudiant));` revient au début du dernier étudiant lu.',
    position: 'Position du curseur en octets de données, à partir de zéro.',
    taillefichier: 'Nombre d’octets de données du fichier ouvert.',
    finfichier: 'Vrai si la prochaine lecture dépasserait la fin.',
    lecture: 'Lire un fichier existant depuis le début.',
    ecriture: 'Créer le fichier ou remplacer tout son contenu.',
    miseajour: 'Lire et remplacer des valeurs existantes.',
    ajout: 'Écrire à la fin sans modifier les valeurs existantes.',
    ecrire: '`Ecrire(f, x);` écrit dans un fichier et avance le curseur. Affiche une ou plusieurs expressions dans la console.\n\n`Ecrire("x = ", x);`',
    lire: '`Lire(f, x);` lit une valeur du fichier. Lit une valeur saisie au clavier dans une variable.\n\n`Lire(x);`',
    longueur: 'Retourne le nombre de caractères d’une chaîne.\n\n`Longueur(s) : Entier`',
    concat: 'Concatène deux chaînes de caractères.\n\n`Concat(s1, s2) : Chaine`',
    souschaine: 'Extrait une sous-chaîne. La première position vaut 1.\n\n`SousChaine(s, debut, longueur) : Chaine`',
    allouer: 'Alloue dynamiquement de la mémoire pour un pointeur.\n\n`p := Allouer(Taille(Entier));`',
    liberer: 'Libère la mémoire allouée dynamiquement pour un pointeur.\n\n`Liberer(p);`',
    taille: 'Taille en octets. Utilisez Taille(Etudiant) pour un type fixe et Taille(e) pour une valeur variable.',
    ascii: 'Renvoie le code du caractère. Exemple : `Ascii(\'A\')` vaut 65.',
    abs: 'Retourne la valeur absolue d’un nombre.',
    sqrt: 'Retourne la racine carrée d’un nombre positif.',
    puissance: 'Calcule `a` élevé à la puissance `b`.',
    min: 'Retourne le minimum de deux valeurs.',
    max: 'Retourne le maximum de deux valeurs.',
};

const KEYWORDS = [
    'Algorithme', 'Var', 'Const', 'Type', 'Enregistrement', 'Debut', 'Fin',
    'Si', 'Alors', 'Sinon', 'Fsi', 'FinSi',
    'Pour', 'Faire', 'FinPour',
    'TantQue', 'FinTantQue',
    'Repeter', 'Jusqua',
    'Fonction', 'Procedure', 'Retourner',
    'Tableau', 'de',
];

const TYPES = ['Entier', 'Reel', 'Chaine', 'Booleen', 'Caractere', 'Fichier'];

const BUILTINS: Array<{ name: string; snippet: string; detail: string }> = [
    { name: 'Ouvrir', snippet: '${1:f} := Ouvrir("${2:notes.bin}", ${3|Lecture,Ecriture,MiseAJour,Ajout|});', detail: 'Ouvrir un fichier binaire' },
    { name: 'Fermer', snippet: 'Fermer(${1:f});', detail: 'Fermer le fichier' },
    { name: 'Pointer', snippet: 'Pointer(${1:f}, Taille(${2:Entier}));', detail: 'Décalage relatif en octets' },
    { name: 'Position', snippet: 'Position(${1:f})', detail: 'Position du curseur' },
    { name: 'TailleFichier', snippet: 'TailleFichier(${1:f})', detail: 'Taille des données en octets' },
    { name: 'FinFichier', snippet: 'FinFichier(${1:f})', detail: 'Tester la fin du fichier' },
    { name: 'Ecrire', snippet: 'Ecrire($1);', detail: 'Console ou Ecrire(f, x)' },
    { name: 'Lire', snippet: 'Lire($1);', detail: 'Clavier ou Lire(f, x)' },
    { name: 'Longueur', snippet: 'Longueur($1)', detail: '(Chaine) : Entier' },
    { name: 'Concat', snippet: 'Concat($1, $2)', detail: '(Chaine, Chaine) : Chaine' },
    { name: 'SousChaine', snippet: 'SousChaine($1, $2, $3)', detail: '(Chaine, Entier, Entier) : Chaine' },
    { name: 'Allouer', snippet: 'Allouer(Taille($1))', detail: 'Allouer mémoire dynamique' },
    { name: 'Taille', snippet: 'Taille($1)', detail: 'Taille d’un type' },
    { name: 'Ascii', snippet: 'Ascii($1)', detail: 'Code d’un caractère' },
    { name: 'Liberer', snippet: 'Liberer($1);', detail: 'Libérer mémoire dynamique' },
    { name: 'Abs', snippet: 'Abs($1)', detail: 'Valeur absolue' },
    { name: 'Sqrt', snippet: 'Sqrt($1)', detail: 'Racine carrée' },
    { name: 'Puissance', snippet: 'Puissance($1, $2)', detail: 'Puissance (a, b)' },
    { name: 'Min', snippet: 'Min($1, $2)', detail: 'Minimum' },
    { name: 'Max', snippet: 'Max($1, $2)', detail: 'Maximum' },
];

const MODES = ['Lecture', 'Ecriture', 'MiseAJour', 'Ajout'];
const OPERATORS = ['Mod', 'Div', 'Et', 'Ou', 'Non'];
const SIGNATURES: Record<string, string[]> = {
    ouvrir: ['Ouvrir(nom : Chaine, mode : Lecture | Ecriture | MiseAJour | Ajout) : Fichier'],
    fermer: ['Fermer(f : Fichier)'], pointer: ['Pointer(f : Fichier, décalage : Entier)'],
    position: ['Position(f : Fichier) : Entier'], taillefichier: ['TailleFichier(f : Fichier) : Entier'],
    finfichier: ['FinFichier(f : Fichier) : Booleen'],
    lire: ['Lire(variable, …)', 'Lire(f : Fichier, variable, …)'],
    ecrire: ['Ecrire(expression, …)', 'Ecrire(f : Fichier, valeur, …)'],
    longueur: ['Longueur(texte : Chaine) : Entier'], concat: ['Concat(texte1, texte2, …) : Chaine'],
    souschaine: ['SousChaine(texte : Chaine, position : Entier, longueur facultative : Entier) : Chaine'],
    allouer: ['Allouer(octets : Entier) : Pointeur'], taille: ['Taille(type ou variable) : Entier'],
    liberer: ['Liberer(p : Pointeur)'], ascii: ['Ascii(c : Caractere) : Entier'],
    abs: ['Abs(nombre)'], sqrt: ['Sqrt(nombre) : Reel'], puissance: ['Puissance(base, exposant)'],
    min: ['Min(a, b, …)', 'Min(tableau)'], max: ['Max(a, b, …)', 'Max(tableau)']
};

const isFile = (s?: SymbolInfo) => /^fichier\b/i.test(s?.type || '');
const plainType = (type: string) => type.toLowerCase().replace(/\s/g, '');
const fileElement = (s?: SymbolInfo) => s?.type.match(/^fichier\s+de\s+(.+)$/i)?.[1];
const priority = (rank: number, name: string) => String(rank) + '_' + name.toLowerCase();
const keywordDoc = (word: string) => Object.prototype.hasOwnProperty.call(KEYWORD_DOCS, word.toLowerCase())
    ? KEYWORD_DOCS[word.toLowerCase()] : undefined;

// The structure is kept for consumers that inspect a source string without an editor.
export function parseAlgoDocument(text: string) {
    const model = new LanguageModel(text);
    return {
        recordTypes: new Map([...model.records].map(([name, record]) =>
            [name.toLowerCase(), record.children.map(f => ({name: f.text, type: f.type}))])),
        variables: new Map([...model.globals].filter(([, s]) => s.kind === 'variable').map(([name, s]) => [name, s.type])),
        functions: new Map([...model.routines].map(([name, s]) =>
            [name, {kind: s.kind === 'function' ? 'Fonction' : 'Procedure', signature: describe(s)}]))
    };
}

function simple(name: string, kind: vscode.CompletionItemKind, rank = 5) {
    const item = new vscode.CompletionItem(name, kind);
    item.sortText = priority(rank, name);
    const doc = keywordDoc(name);
    if (doc) { item.documentation = new vscode.MarkdownString(doc); }
    return item;
}

function symbolItem(s: SymbolInfo, rank: number) {
    const K = vscode.CompletionItemKind;
    const item = new vscode.CompletionItem(s.text, {
        field: K.Field, record: K.Struct, variable: K.Variable, parameter: K.Variable,
        constant: K.Constant, function: K.Function, procedure: K.Method
    }[s.kind]);
    item.sortText = priority(rank, s.text);
    item.detail = describe(s);
    const origin = s.owner ? (s.kind === 'field' ? 'Champ de ' : 'Dans ') + s.owner.text : '';
    item.documentation = new vscode.MarkdownString([origin, s.comment].filter(Boolean).join('\n\n'));
    return item;
}

function accepts(s: SymbolInfo, expected?: string) {
    if (!expected || s.kind === 'constant') { return false; }
    const type = plainType(s.type), target = plainType(expected);
    return type + s.dimensions === target || (type === 'chaine' && target === 'chaine') ||
        (target === 'entier' && type === 'entier' && !s.dimensions);
}

export class AlgoCompletionProvider implements vscode.CompletionItemProvider {
    provideCompletionItems(document: vscode.TextDocument, position: vscode.Position): vscode.CompletionItem[] {
        const model = modelFor(document);
        const offset = document.offsetAt(position);
        if (model.excludedAt(offset)) { return []; }
        const line = document.lineAt(position).text;
        const prefix = line.slice(0, position.character);
        const start = offset - (prefix.match(/[a-zA-Z_éÉ][a-zA-Z_0-9éÉ]*$/)?.[0].length || 0);
        const prev = model.before(start);
        const op = model.tokens[prev]?.text;
        const fields = model.members(prev, offset);
        if (fields) { return fields.map(f => symbolItem(f, 0)); }

        const K = vscode.CompletionItemKind;
        const visible = model.visible(offset);
        const values = [...visible.values()];
        const files = values.filter(isFile);
        const call = model.callAt(start);
        const builtin = call?.name.toLowerCase();
        const argument = call?.index ?? -1;
        const handle = call && visible.get(call.first);
        const suffix = line.slice(position.character).replace(/^[a-zA-Z_0-9éÉ]*/, '').trimStart();
        const existingCall = suffix.startsWith('(');
        const existingEnd = suffix.startsWith(';');
        const types = () => [...TYPES.map(t => simple(t, K.TypeParameter, 2)),
            ...[...model.records.values()].map(r => symbolItem(r, 1))];

        if (op === ':' || (op === '^' && model.tokens[prev - 1]?.text === ':') ||
            op?.toLowerCase() === 'de') {
            const items = types();
            if (op === ':') {
                const file = simple('Fichier de', K.Snippet, 2);
                file.insertText = new vscode.SnippetString('Fichier de ${1:Entier}');
                items.push(file);
            }
            return items;
        }
        if (builtin === 'ouvrir' && argument === 1) {
            return MODES.map(m => simple(m, K.EnumMember, 0));
        }
        if (argument === 0 && ['pointer','fermer','position','taillefichier','finfichier'].includes(builtin || '')) {
            return files.map(f => symbolItem(f, 0));
        }
        if (builtin === 'taille') {
            return [...types().filter(i => i.label !== 'Fichier'), ...values.map(s => symbolItem(s, 1))];
        }
        if (builtin === 'liberer') {
            return values.filter(v => v.type.startsWith('^')).map(s => symbolItem(s, 0));
        }
        const callee = call && model.routines.get(call.name);
        const param = callee?.children.filter(s => s.kind === 'parameter')[argument];
        const assigned = [':=', '<-', '='].includes(op) ? visible.get(model.tokens[prev - 1]?.text) : undefined;
        const fileIO = (builtin === 'lire' || builtin === 'ecrire') && argument > 0 && isFile(handle);
        const expected = fileIO ? fileElement(handle) : param?.type ||
            (builtin === 'pointer' && argument === 1 ? 'Entier' :
            (builtin === 'longueur' || builtin === 'ouvrir' || (builtin === 'souschaine' && argument === 0)) ?
                'Chaine' : assigned?.type);
        const writable = builtin === 'lire' || param?.byRef;
        const candidates = values.filter(v => (!writable || v.kind !== 'constant') &&
            (!isFile(v) || (argument === 0 && (builtin === 'lire' || builtin === 'ecrire')) ||
             isFile(param) || (!call && !assigned)));
        const items = candidates.map(v => symbolItem(v, accepts(v, expected) ? 0 : v.owner ? 1 : 2));
        if (writable) { return items; }
        const expression = !!call || op === ':=' || op === '<-' || op === '=' ||
            /^(?:si|tantque|retourner|jusqua)$/i.test(op || '');
        const afterAssignment = [':=', '<-', '='].includes(op);
        if (!expression) {
            for (const word of KEYWORDS) {
                if (word === 'Retourner' && model.scope(offset)?.kind !== 'function') { continue; }
                items.push(simple(word, K.Keyword, 4));
            }
        }
        for (const word of ['Vrai', 'Faux', 'NIL']) {
            const rank = (expected?.toLowerCase() === 'booleen' && word !== 'NIL') ||
                (expected?.startsWith('^') && word === 'NIL') ? 0 : 5;
            items.push(simple(word, K.Constant, rank));
        }
        for (const word of OPERATORS) { items.push(simple(word, K.Operator)); }

        const insert = (item: vscode.CompletionItem, snippet: string) => {
            if (existingCall) { return; }
            item.insertText = new vscode.SnippetString(existingEnd ? snippet.replace(/;$/, '') : snippet);
            if (snippet.includes('(') && snippet.includes('$')) {
                item.command = {command: 'editor.action.triggerParameterHints', title: 'Afficher les paramètres'};
            }
        };
        for (const s of model.routines.values()) {
            if (expression && s.kind === 'procedure') { continue; }
            const item = symbolItem(s, expected && plainType(expected) === plainType(s.type) ? 0 : 3);
            const slots = s.children.filter(c => c.kind === 'parameter')
                .map((p, i) => '${' + (i + 1) + ':' + p.text + '}');
            insert(item, s.text + '(' + slots.join(', ') + ')' + (s.kind === 'procedure' ? ';' : ''));
            items.push(item);
        }
        const defaultHandle = files.find(f => f.owner) || files[0];
        for (const b of BUILTINS) {
            if (model.routines.has(b.name)) { continue; }
            const opening = b.name === 'Ouvrir';
            if (expression && b.snippet.endsWith(';') && !(opening && afterAssignment && (!assigned || isFile(assigned)))) { continue; }
            if (opening && call) { continue; }
            const allocate = b.name === 'Allouer' && assigned?.type.startsWith('^');
            const item = simple(b.name, K.Function, opening && isFile(assigned) || allocate ? 0 : 3);
            item.detail = SIGNATURES[b.name.toLowerCase()]?.[0] || b.detail;
            let snippet = opening && afterAssignment
                ? 'Ouvrir("${1:notes.bin}", ${2|Lecture,Ecriture,MiseAJour,Ajout|});'
                : b.snippet;
            if (defaultHandle) {
                snippet = snippet.replace('${1:f}', '${1:' + defaultHandle.text + '}');
                if (b.name === 'Pointer') {
                    const type = fileElement(defaultHandle);
                    if (type && /^[a-zA-Z_éÉ]\w*$/.test(type)) { snippet = snippet.replace(':Entier}', ':' + type + '}'); }
                }
            }
            if (allocate) { snippet = 'Allouer(Taille(${1:' + assigned!.type.slice(1) + '}))'; }
            insert(item, snippet);
            items.push(item);
        }
        return items;
    }
}

function wordAt(document: vscode.TextDocument, position: vscode.Position) {
    const model = modelFor(document);
    const offset = document.offsetAt(position);
    let i = model.before(offset + 1);
    // Navigation at the end of a name should still work next to punctuation.
    if (model.tokens[i]?.start === offset && !/^[a-zA-Z_éÉ]/.test(model.tokens[i].text)
        && model.tokens[i - 1]?.end === offset) { i--; }
    const token = model.tokens[i];
    if (!token || offset > token.end || model.excludedAt(offset)) { return; }
    return {model, token, symbol: model.symbolAt(i)};
}

export class AlgoHoverProvider implements vscode.HoverProvider {
    provideHover(document: vscode.TextDocument, position: vscode.Position): vscode.Hover | undefined {
        const word = wordAt(document, position);
        if (!word) { return; }
        const {token, symbol} = word;
        const doc = new vscode.MarkdownString();
        if (symbol) {
            const fields = symbol.kind === 'record' ?
                '\nDebut\n' + symbol.children.map(s => '    ' + describe(s) + ';').join('\n') + '\nFin;' : '';
            doc.appendCodeblock(describe(symbol) + fields, 'algo');
            if (symbol.owner) { doc.appendText('\n\n' + describe(symbol.owner)); }
            if (symbol.comment) { doc.appendText('\n\n' + symbol.comment); }
        } else {
            const help = keywordDoc(token.text);
            if (!help) { return; }
            const signature = SIGNATURES[token.text.toLowerCase()]?.[0];
            if (signature) { doc.appendCodeblock(signature, 'algo'); }
            doc.appendMarkdown(help);
        }
        return new vscode.Hover(doc, new vscode.Range(document.positionAt(token.start), document.positionAt(token.end)));
    }
}

export class AlgoSignatureProvider implements vscode.SignatureHelpProvider {
    provideSignatureHelp(document: vscode.TextDocument, position: vscode.Position): vscode.SignatureHelp | undefined {
        const model = modelFor(document);
        const offset = document.offsetAt(position);
        if (model.excludedAt(offset)) { return; }
        const call = model.callAt(offset);
        if (!call) { return; }
        const fn = model.routines.get(call.name);
        const key = call.name.toLowerCase();
        const labels = fn ? [describe(fn)] : SIGNATURES[key];
        if (!Array.isArray(labels)) { return; }
        const first = model.visible(offset).get(call.first);
        const help = new vscode.SignatureHelp();
        help.signatures = labels.map(label => {
            const info = new vscode.SignatureInformation(label, fn?.comment || keywordDoc(call.name));
            const params = label.slice(label.indexOf('(') + 1, label.lastIndexOf(')'));
            info.parameters = params ? params.split(', ').map(p => new vscode.ParameterInformation(p)) : [];
            return info;
        });
        const alternative = (['lire','ecrire'].includes(key) && isFile(first)) ||
            (['min','max'].includes(key) && first?.dimensions && call.index === 0);
        help.activeSignature = labels.length > 1 && alternative ? 1 : 0;
        help.activeParameter = Math.max(0, Math.min(call.index, help.signatures[help.activeSignature].parameters.length - 1));
        return help;
    }
}

export class AlgoNavigation implements vscode.DefinitionProvider, vscode.ReferenceProvider, vscode.DocumentSymbolProvider {
    private location(doc: vscode.TextDocument, t: {start: number; end: number}) {
        return new vscode.Location(doc.uri, new vscode.Range(doc.positionAt(t.start), doc.positionAt(t.end)));
    }

    provideDefinition(doc: vscode.TextDocument, pos: vscode.Position) {
        const symbol = wordAt(doc, pos)?.symbol;
        return symbol ? this.location(doc, symbol) : undefined;
    }

    provideReferences(doc: vscode.TextDocument, pos: vscode.Position, context: vscode.ReferenceContext) {
        const word = wordAt(doc, pos);
        if (!word?.symbol) { return []; }
        const {model, symbol} = word;
        const locations: vscode.Location[] = [];
        model.tokens.forEach((t, i) => {
            if (t.text === symbol.text && (context.includeDeclaration || t.start !== symbol.start) &&
                model.symbolAt(i) === symbol) {
                locations.push(this.location(doc, t));
            }
        });
        return locations;
    }

    provideDocumentSymbols(doc: vscode.TextDocument): vscode.DocumentSymbol[] {
        const K = vscode.SymbolKind;
        const symbol = (s: SymbolInfo): vscode.DocumentSymbol => {
            const kind = {field: K.Field, record: K.Struct, function: K.Function, procedure: K.Method,
                constant: K.Constant, parameter: K.Variable, variable: K.Variable}[s.kind];
            const selection = this.location(doc, s).range;
            const range = new vscode.Range(selection.start, doc.positionAt(s.until));
            const item = new vscode.DocumentSymbol(s.text, describe(s), kind, range, selection);
            item.children = s.children.map(symbol);
            return item;
        };
        return modelFor(doc).roots.map(symbol);
    }
}
