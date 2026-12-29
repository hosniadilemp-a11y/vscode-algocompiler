// A tolerant, document-local index. Token offsets are UTF-16 like VS Code.
// This is also usable before a program has a Debut, a final Fin or balanced calls.
import type { TextDocument } from 'vscode';

export interface Token { text: string; start: number; end: number }
export type Kind = 'variable' | 'parameter' | 'constant' | 'field' | 'record' | 'function' | 'procedure';
export interface SymbolInfo extends Token {
    kind: Kind;
    type: string;
    dimensions: string;
    byRef?: boolean;
    owner?: SymbolInfo;
    children: SymbolInfo[];
    until: number;
    comment?: string;
}

const identifier = /^[a-zA-Z_éÉ][a-zA-Z_0-9éÉ]*$/;
const lex = /\/\/[^\n]*|#(?!\d)[^\n]*|"[^"\n]*"?|'[^'\n]*'?|[a-zA-Z_éÉ][a-zA-Z_0-9éÉ]*|\d+(?:\.\d+)?|#0|->|:=|<-|<>|<=|>=|\S/g;
const section = /^(?:algorithme|debut|var|const|type|fonction|procedure|fin)$/i;
const isRoutine = (s: SymbolInfo) => s.kind === 'function' || s.kind === 'procedure';

export function describe(s: SymbolInfo): string {
    if (isRoutine(s)) {
        const parameters = s.children.filter(c => c.kind === 'parameter').map(describe).join(', ');
        return (s.kind === 'function' ? 'Fonction ' : 'Procedure ') + s.text + '(' + parameters + ')' +
            (s.type ? ' : ' + s.type : '');
    }
    if (s.kind === 'record') { return 'Type ' + s.text + ' = Enregistrement'; }
    if (s.kind === 'constant') { return 'Const ' + s.text + ' = ' + s.type; }
    return (s.byRef ? 'Var ' : '') + s.text + s.dimensions + ' : ' + s.type;
}

export class LanguageModel {
    readonly tokens: Token[] = [];
    readonly roots: SymbolInfo[] = [];
    readonly records = new Map<string, SymbolInfo>();
    readonly routines = new Map<string, SymbolInfo>();
    readonly globals = new Map<string, SymbolInfo>();
    private readonly declarations = new Map<number, SymbolInfo>();
    private readonly excluded: Array<[number, number]> = [];
    private readonly matching = new Map<number, number>();

    constructor(readonly source: string) {
        const opens: number[] = [];
        for (const m of source.matchAll(lex)) {
            const text = m[0], start = m.index!, end = start + text.length;
            if (/^(?:\/\/|#(?!0))/.test(text)) {
                this.excluded.push([start, end]);
                continue;
            }
            if (/^['"]/.test(text)) {
                const closed = text.length > 1 && text.endsWith(text[0]);
                this.excluded.push([start, closed ? end - 1 : end]);
            }
            if (text === '(' || text === '[') { opens.push(this.tokens.length); }
            if (text === ')' || text === ']') {
                const open = opens.pop();
                if (open !== undefined) {
                    this.matching.set(open, this.tokens.length);
                    this.matching.set(this.tokens.length, open);
                }
            }
            this.tokens.push({text, start, end});
        }
        this.parse();
    }

    excludedAt(offset: number): boolean {
        return this.excluded.some(([a, b]) => offset > a && offset <= b);
    }

    // Index of the last token starting strictly before the cursor.
    before(offset: number): number {
        let lo = 0, hi = this.tokens.length;
        while (lo < hi) {
            const mid = (lo + hi) >>> 1;
            if (this.tokens[mid].start < offset) { lo = mid + 1; } else { hi = mid; }
        }
        return lo - 1;
    }

    private text(i: number): string { return this.tokens[i]?.text || ''; }

    private add(i: number, kind: Kind, type: string, owner?: SymbolInfo, dimensions = '', byRef = false) {
        const token = this.tokens[i];
        const s: SymbolInfo = {...token, kind, type, dimensions, byRef, owner, children: [], until: token.end};
        if (kind !== 'parameter') {
            const line = this.source.lastIndexOf('\n', token.start - 1);
            const match = this.source.slice(this.source.lastIndexOf('\n', line - 1) + 1, line)
                .match(/^\s*(?:\/\/|#)\s*(.+?)\s*$/);
            if (line > 0 && match) { s.comment = match[1]; }
        }
        this.declarations.set(token.start, s);
        if (owner) { owner.children.push(s); } else { this.roots.push(s); }
        if (kind === 'record') { this.records.set(token.text, s); }
        else if (isRoutine(s)) { this.routines.set(token.text, s); }
        else if (!owner) { this.globals.set(token.text, s); }
        return s;
    }

    private readType(start: number): [string, number] {
        let i = start;
        if (/^fichier$/i.test(this.text(i)) && /^de$/i.test(this.text(i + 1))) { i += 2; }
        while (this.text(i) === '^') { i++; }
        if (!identifier.test(this.text(i)) || section.test(this.text(i))) { return ['', start]; }
        i++;
        while (this.text(i) === '[' && this.matching.has(i)) { i = this.matching.get(i)! + 1; }
        const type = this.tokens.slice(start, i).map(t => t.text).join(' ').replace(/\^ /g, '^')
            .replace(/ \[ /g, '[').replace(/ \]/g, ']');
        return [type, i];
    }

    private declaration(start: number, kind: Kind, owner?: SymbolInfo): number {
        let i = start;
        const byRef = kind === 'parameter' && /^var$/i.test(this.text(i));
        if (byRef) { i++; }
        const names: Array<[number, string]> = [];
        while (identifier.test(this.text(i)) && !section.test(this.text(i))) {
            const name = i++;
            let dimensions = '';
            while (this.text(i) === '[' && this.matching.has(i)) {
                const end = this.matching.get(i)!;
                dimensions += this.source.slice(this.tokens[i].start, this.tokens[end].end);
                i = end + 1;
            }
            names.push([name, dimensions]);
            if (this.text(i) !== ',') { break; }
            i++;
        }
        if (!names.length || this.text(i) !== ':') { return start; }
        const [type, end] = this.readType(i + 1);
        if (!type) { return start; }
        for (const [name, dims] of names) { this.add(name, kind, type, owner, dims, byRef); }
        return end;
    }

    private parse(): void {
        let owner: SymbolInfo | undefined;
        let mode: 'variable' | 'field' | 'constant' | undefined;
        for (let i = 0; i < this.tokens.length;) {
            const word = this.text(i).toLowerCase();
            if (word === 'algorithme') {
                if (owner) { owner.until = this.tokens[i].start; }
                owner = undefined; mode = undefined; i += 2;
            } else if (word === 'type' && identifier.test(this.text(i + 1)) &&
                       this.text(i + 2) === '=' && /^enregistrement$/i.test(this.text(i + 3))) {
                owner = this.add(i + 1, 'record', this.text(i + 1));
                owner.until = this.source.length;
                mode = 'field'; i += 4;
            } else if ((word === 'fonction' || word === 'procedure') && identifier.test(this.text(i + 1))) {
                if (owner) { owner.until = this.tokens[i].start; }
                owner = this.add(i + 1, word === 'fonction' ? 'function' : 'procedure', '');
                owner.until = this.source.length;
                mode = undefined; i += 2;
                if (this.text(i) === '(') {
                    i++;
                    while (i < this.tokens.length && this.text(i) !== ')') {
                        const end = this.declaration(i, 'parameter', owner);
                        if (end === i) { break; }
                        i = end;
                        if (this.text(i) !== ',') { break; }
                        i++;
                    }
                    if (this.text(i) === ')') { i++; }
                }
                if (this.text(i) === ':') { [owner.type, i] = this.readType(i + 1); }
            } else if (word === 'fin' && !/^(pour|tant|tantque|si)$/i.test(this.text(i + 1))) {
                if (owner) { owner.until = this.tokens[i].end; }
                owner = undefined; mode = undefined; i++;
            } else if (word === 'debut') {
                if (owner?.kind !== 'record') { mode = undefined; }
                i++;
            } else if (word === 'var' || word === 'const') {
                mode = word === 'var' ? 'variable' : 'constant'; i++;
            } else if (mode === 'constant' && identifier.test(word) && this.text(i + 1) === '=' && this.text(i + 2)) {
                const value = i + (/^[+-]$/.test(this.text(i + 2)) && this.text(i + 3) ? 3 : 2);
                this.add(i, 'constant', this.source.slice(this.tokens[i + 2].start, this.tokens[value].end), owner);
                i = value + 1;
            } else if (mode && mode !== 'constant' && identifier.test(word)) {
                i = Math.max(i + 1, this.declaration(i, mode, owner));
            } else { i++; }
        }
    }

    scope(offset: number): SymbolInfo | undefined {
        return [...this.routines.values()].find(s => s.start <= offset && offset < s.until);
    }

    visible(offset: number): Map<string, SymbolInfo> {
        const entries = new Map(this.globals);
        for (const s of this.scope(offset)?.children || []) { entries.set(s.text, s); }
        return entries;
    }

    // Resolve a chain from the right. Traverse bracket pairs instead of parsing
    // the index expression, so even rows[index(i, j)].child-> works.
    private value(end: number, offset: number, depth = 0): {type: string; rank: number} | undefined {
        if (depth > 48 || end < 0) { return; }
        let rank = 0, deref = 0;
        while (this.text(end) === ']' || this.text(end) === '^') {
            if (this.text(end) === '^') { deref++; end--; }
            else { rank++; end = (this.matching.get(end) ?? 0) - 1; }
        }
        if (this.text(end) === ')') {
            const open = this.matching.get(end);
            if (open === undefined) { return; }
            const fn = this.routines.get(this.text(open - 1));
            if (!fn) { return this.value(end - 1, offset, depth + 1); }
            return {type: fn.type, rank: 0};
        }
        const name = this.text(end);
        const members = this.members(end - 1, offset, depth + 1);
        const s = members ? members.find(f => f.text === name) : this.visible(offset).get(name);
        if (!s) { return; }
        let type = s.type;
        let remaining = (s.dimensions.match(/\[/g) || []).length - rank;
        while (remaining < 0 && type.startsWith('^')) { type = type.slice(1); remaining++; }
        while (deref-- > 0) {
            if (!type.startsWith('^')) { return; }
            type = type.slice(1);
        }
        return {type, rank: remaining};
    }

    members(op: number, offset: number, depth = 0): SymbolInfo[] | undefined {
        const operator = this.text(op);
        if (operator !== '.' && operator !== '->') { return; }
        const v = this.value(op - 1, offset, depth);
        if (!v || v.rank !== 0 || (operator === '->') !== v.type.startsWith('^')) { return []; }
        const name = operator === '->' ? v.type.slice(1) : v.type;
        return this.records.get(name)?.children || [];
    }

    symbolAt(i: number): SymbolInfo | undefined {
        const t = this.tokens[i];
        if (!t || !identifier.test(t.text)) { return; }
        const declaration = this.declarations.get(t.start);
        if (declaration) { return declaration; }
        const fields = this.members(i - 1, t.start);
        if (fields) { return fields.find(s => s.text === t.text); }
        if (this.text(i + 1) === '(') { return this.routines.get(t.text); }
        if ([':', '^', 'de'].includes(this.text(i - 1).toLowerCase())) { return this.records.get(t.text); }
        return this.visible(t.start).get(t.text) || this.records.get(t.text);
    }

    callAt(offset: number) {
        let commas = 0;
        for (let i = this.before(offset); i >= 0; i--) {
            const t = this.text(i);
            if (t === ';') { break; }
            if (t === ')' || t === ']') { i = this.matching.get(i) ?? i; continue; }
            if (t === ',') { commas++; }
            if (t !== '(' || !identifier.test(this.text(i - 1))) { continue; }
            if (/^(fonction|procedure)$/i.test(this.text(i - 2))) { return; }
            const name = this.text(i - 1);
            if (/^(si|tantque|retourner|jusqua|alors|faire|ou|et|non|debut|sinon)$/i.test(name)) { continue; }
            return { name, index: commas, first: this.text(i + 1), open: i };
        }
    }
}

const cache = new WeakMap<TextDocument, {version: number; model: LanguageModel}>();
export function modelFor(doc: TextDocument): LanguageModel {
    const previous = cache.get(doc);
    if (previous && previous.version === doc.version) { return previous.model; }
    const model = new LanguageModel(doc.getText());
    cache.set(doc, {version: doc.version, model});
    return model;
}
