'use strict';
const vscode = acquireVsCodeApi();
const main = document.getElementById('memory');
function el(tag, text, css = '') {
    const node = document.createElement(tag);
    if (text !== undefined) { node.textContent = text; }
    node.className = css;
    return node;
}
function section(title, count) {
    const s = el('section');
    const h = el('h2', title);
    if (count !== undefined) { h.append(el('small', String(count))); }
    s.append(h);
    main.append(s);
    return s;
}
function render(data) {
    main.replaceChildren();
    if (!data) {
        main.append(el('p', 'Lancez le débogage pour examiner la mémoire.'));
        return;
    }
    const stack = section('Pile d’appels', data.stack.length);
    for (const [i, frame] of data.stack.entries()) {
        const row = el('div', undefined, i ? 'frame' : 'frame active');
        row.append(el('b', frame.name), el('small', 'Ligne ' + frame.line));
        stack.append(row);
    }
    for (const file of data.files || []) {
        const s = section(file.name + ' · ' + file.path, file.mode);
        const bar = el('progress');
        bar.max = Math.max(1, file.size);
        bar.value = file.position;
        bar.setAttribute('aria-label', 'Position du curseur en octets');
        s.append(el('div', 'Curseur · ' + file.position + ' / ' + file.size + ' octets'), bar,
            el('div', file.eof ? 'Fin du fichier' : 'Prochaine valeur · ' + file.next + ' / ' + file.count));
    }
    for (const grid of data.grids) {
        const dims = (grid.rows > 1 ? grid.rows + ' × ' : '') + grid.cols;
        const s = section(grid.name + '  ' + grid.addr, dims);
        const scroll = el('div', undefined, 'scroll');
        const table = el('table');
        table.setAttribute('aria-label', grid.name);
        const head = el('tr');
        head.append(el('th', ''));
        for (let j = 0; j < Math.min(grid.cols, 16); j++) { head.append(el('th', j)); }
        table.append(head);
        for (const [index, row] of grid.data.entries()) {
            const tr = el('tr');
            tr.append(el('th', grid.rows > 1 ? index : ''));
            for (const [col, val] of row.entries()) {
                const cell = el('td', val);
                cell.title = grid.name + (grid.rows > 1 ? '[' + index + ']' : '') + '[' + col + '] = ' + val;
                tr.append(cell);
            }
            table.append(tr);
        }
        scroll.append(table);
        s.append(scroll);
        if (grid.rows > 12 || grid.cols > 16) { s.append(el('small', 'Aperçu limité à 12 lignes et 16 colonnes.')); }
    }
    for (const chain of data.chains) {
        const s = section(chain.name);
        const row = el('div', undefined, 'chain scroll');
        for (const node of chain.nodes) {
            const card = el('div', undefined, 'node');
            card.append(el('small', node.addr), el('b', node.value));
            row.append(card, el('span', '→', 'arrow'));
        }
        row.append(el('code', chain.tail));
        s.append(row);
    }
    if (data.arrows.length) {
        const s = section('Pointeurs');
        for (const link of data.arrows) {
            const row = el('div', undefined, 'pointer');
            row.append(el('b', link.name), el('small', link.origin), el('span', '→', 'arrow'), el('code', link.target));
            s.append(row);
        }
    }
    if (data.blocks.length) {
        const s = section('Tas', data.blocks.length);
        for (const block of data.blocks) {
            const row = el('div', undefined, 'block');
            row.append(el('code', block.addr));
            for (const [key, value] of block.fields) {
                const field = el('span');
                field.append(el('small', key + ' '), el('b', value));
                row.append(field);
            }
            s.append(row);
        }
    }
}
window.addEventListener('message', e => {
    if (e.data.type === 'memory') { render(e.data.payload); }
});
vscode.postMessage('ready');
