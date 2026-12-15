import { Node } from '@tiptap/react';
import { marked } from 'marked';
import type { Token, Tokens } from 'marked';

// The editor has no table editing. A markdown table is held as one block that shows the table and gives
// back its markdown unchanged, so loading or editing a section never flattens a table into run-together words.

export const TABLE_ATTR = 'data-md-table';

/** The HTML the editor's markdown renderer writes for a table: the block that holds its markdown. */
export const tableBlockHtml = (raw: string): string =>
    `<div ${TABLE_ATTR}="${encodeURIComponent(raw.trim())}"><table></table></div>`;

/** The markdown a table block holds, or null for any other element. */
export function tableMarkdownOf(element: HTMLElement): string | null {
    const encoded = element.getAttribute?.(TABLE_ATTR);
    if (encoded === null || encoded === undefined) return null;
    try {
        return decodeURIComponent(encoded);
    } catch {
        return encoded;
    }
}

const INLINE_TAGS: Record<string, string> = { strong: 'strong', em: 'em', del: 's', codespan: 'code' };

// Cell text is built as DOM nodes, never as HTML, so nothing in a cell can run as markup.
function appendInline(parent: HTMLElement, tokens: Token[] | undefined, fallback: string) {
    if (!tokens || tokens.length === 0) {
        parent.append(fallback);
        return;
    }
    for (const token of tokens) {
        const tag = INLINE_TAGS[token.type];
        if (tag) {
            const el = document.createElement(tag);
            if (token.type === 'codespan') el.textContent = (token as Tokens.Codespan).text;
            else appendInline(el, (token as Tokens.Generic).tokens, (token as Tokens.Generic).text ?? '');
            parent.append(el);
        } else if (token.type === 'br') {
            parent.append(document.createElement('br'));
        } else if (token.type === 'image') {
            parent.append((token as Tokens.Image).text);
        } else {
            const generic = token as Tokens.Generic;
            if (generic.tokens && generic.tokens.length > 0) appendInline(parent, generic.tokens, generic.text ?? '');
            else parent.append(generic.text ?? generic.raw ?? '');
        }
    }
}

/** A table element drawn from markdown; text that holds no table is shown as it is. */
export function renderTable(markdown: string): HTMLElement {
    const table = marked.lexer(markdown).find(t => t.type === 'table') as Tokens.Table | undefined;
    if (!table) {
        const pre = document.createElement('pre');
        pre.textContent = markdown;
        return pre;
    }
    const cell = (tag: 'th' | 'td', c: Tokens.TableCell) => {
        const el = document.createElement(tag);
        el.className = 'border border-slate-300 px-2 py-1 align-top';
        if (c.align) el.style.textAlign = c.align;
        appendInline(el, c.tokens, c.text);
        return el;
    };
    const el = document.createElement('table');
    el.className = 'my-2 border-collapse text-sm';
    const head = el.createTHead().insertRow();
    for (const c of table.header) head.append(cell('th', c));
    const body = el.createTBody();
    for (const row of table.rows) {
        const tr = body.insertRow();
        for (const c of row) tr.append(cell('td', c));
    }
    return el;
}

/** The editor's table block: shown as a table, kept as its markdown. */
export const MarkdownTable = Node.create({
    name: 'markdownTable',
    group: 'block',
    atom: true,
    selectable: true,
    draggable: false,

    addAttributes() {
        return {
            markdown: {
                default: '',
                parseHTML: element => tableMarkdownOf(element) ?? '',
                renderHTML: attributes => ({ [TABLE_ATTR]: encodeURIComponent(attributes.markdown ?? '') }),
            },
        };
    },

    parseHTML() {
        return [{ tag: `div[${TABLE_ATTR}]`, priority: 100 }];
    },

    renderHTML({ HTMLAttributes }) {
        // The empty table keeps the block from looking blank to the markdown converter
        return ['div', HTMLAttributes, ['table']];
    },

    addNodeView() {
        return ({ node }) => {
            const dom = document.createElement('div');
            dom.className = 'overflow-x-auto';
            dom.contentEditable = 'false';
            dom.append(renderTable(node.attrs.markdown));
            return { dom };
        };
    },
});
