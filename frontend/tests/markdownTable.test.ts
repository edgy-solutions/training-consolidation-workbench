// The editor's table block: it keeps a table's markdown exactly and shows the table without running markup.
import { describe, expect, it } from 'vitest';
import { renderTable, tableBlockHtml, tableMarkdownOf } from '../src/markdownTable';

const TABLE = '| Tool | Use |\n| --- | :---: |\n| **Spoke key** | Tension |\n| Rag | <img src=x onerror="window.hit=1"> |';

const block = (raw: string) => {
    const host = document.createElement('div');
    host.innerHTML = tableBlockHtml(raw);
    return host.firstElementChild as HTMLElement;
};

describe('the table block', () => {
    it('gives back the markdown it was made from, trimmed', () => {
        expect(tableMarkdownOf(block(`${TABLE}\n\n`))).toBe(TABLE);
    });

    it('is not a table block for any other element', () => {
        expect(tableMarkdownOf(document.createElement('div'))).toBeNull();
    });

    it('shows the header and every row as cells', () => {
        const table = renderTable(TABLE);
        expect([...table.querySelectorAll('th')].map(c => c.textContent)).toEqual(['Tool', 'Use']);
        expect([...table.querySelectorAll('tbody tr')].map(r => [...r.querySelectorAll('td')].map(c => c.textContent)))
            .toEqual([['Spoke key', 'Tension'], ['Rag', '<img src=x onerror="window.hit=1">']]);
    });

    it('keeps bold text bold and the column alignment', () => {
        const table = renderTable(TABLE);
        expect(table.querySelector('td strong')?.textContent).toBe('Spoke key');
        expect((table.querySelectorAll('th')[1] as HTMLElement).style.textAlign).toBe('center');
    });

    it('shows markup in a cell as text, never as an element', () => {
        const table = renderTable(TABLE);
        expect(table.querySelector('img')).toBeNull();
    });

    it('shows text that holds no table as it is', () => {
        const shown = renderTable('just words');
        expect(shown.tagName).toBe('PRE');
        expect(shown.textContent).toBe('just words');
    });
});
