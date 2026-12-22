// The slide plan operations: pure, lossless where they say so, and never changing what they are given.
import { describe, expect, it } from 'vitest';
import type { SlidePlan } from '../src/api';
import {
    addAfter, deletePlan, linesUsed, markdownBlocks, mergeWithNext, onePlanView, moveDown, moveUp, restorePlan, setContent, setSources,
    setTitle, setType, splitMarkdownAt, splitPlan, toggleSource,
} from '../src/slidePlans';

const TABLE = '| Tool | Use |\n| --- | --- |\n| Spoke key | Tension |';

// The texts the end-to-end world uses, and a mix of every block kind.
const TEXTS = [
    'Knead until the dough is smooth and springs back.',
    'Tighten each spoke a quarter turn at a time.',
    `Tools for the job.\n\n${TABLE}\n`,
    `## Truing\n\nTighten each spoke a *quarter* turn.\n\n- check the rim\n- spin the wheel\n\n${TABLE}\n`,
    'Knead until smooth.\n\n1. mix\n2. rest\n',
    'Cover the bowl and wait **one hour**.\n',
    '# Heading\n\nIntro line.\n\n```js\nconst a = 1;\n\nconst b = 2;\n```\n\n- one\n- two\n\n> quoted\n\nEnd.',
];

const plan = (n: number, extra: Partial<SlidePlan> = {}): SlidePlan => ({
    id: `p${n}`, title: `Slide ${n}`, slide_type: 'documentary', content_markdown: `Text ${n}.`,
    source_slide_ids: [`s${n}`, 'shared'], origin: 'synthesized', ...extra,
});
const three = () => [plan(1), plan(2), plan(3)];
const ids = () => { let n = 0; return () => `new${++n}`; };
const frozen = <T,>(v: T): T => {
    const f = (x: unknown) => { if (x && typeof x === 'object') { Object.freeze(x); Object.values(x).forEach(f); } };
    f(v);
    return v;
};

describe('splitPlan', () => {
    it('keeps the first half, adds the second after it with a copy of the sources, and marks both edited', () => {
        const out = splitPlan(three(), 1, 'Before.', 'After.', ids());
        expect(out.map(p => p.id)).toEqual(['p1', 'p2', 'new1', 'p3']);
        expect(out[1]).toMatchObject({ content_markdown: 'Before.', title: 'Slide 2', origin: 'edited' });
        expect(out[2]).toEqual({ id: 'new1', title: 'Slide 2 (2)', slide_type: 'documentary', content_markdown: 'After.',
            source_slide_ids: ['s2', 'shared'], origin: 'edited' });
        expect(out[2].source_slide_ids).not.toBe(out[1].source_slide_ids);
    });
    it('gives the new plan the same type', () => {
        const out = splitPlan([plan(1, { slide_type: 'split' })], 0, 'a', 'b', ids());
        expect(out[1].slide_type).toBe('split');
    });
});

describe('mergeWithNext', () => {
    it('joins the texts with one blank line, unions the sources in order and keeps the first title and type', () => {
        const plans = [plan(1, { slide_type: 'split' }), plan(2, { content_markdown: '\n  Second.\n' })];
        plans[0].content_markdown = 'First.\n\n';
        const out = mergeWithNext(plans, 0);
        expect(out).toHaveLength(1);
        expect(out[0]).toMatchObject({ id: 'p1', title: 'Slide 1', slide_type: 'split', content_markdown: 'First.\n\nSecond.\n',
            source_slide_ids: ['s1', 'shared', 's2'], origin: 'edited' });
    });
    it('uses just the other text when one is empty', () => {
        expect(mergeWithNext([plan(1, { content_markdown: '' }), plan(2)], 0)[0].content_markdown).toBe('Text 2.');
        expect(mergeWithNext([plan(1), plan(2, { content_markdown: '  ' })], 0)[0].content_markdown).toBe('Text 1.');
    });
    it('does nothing on the last plan', () => {
        const plans = three();
        expect(mergeWithNext(plans, 2)).toEqual(plans);
    });
});

describe('split then merge', () => {
    it.each(TEXTS)('gives back the content and the sources (%#)', (text) => {
        const blocks = markdownBlocks(text);
        for (let b = 1; b < blocks.length; b++) {
            const [before, after] = splitMarkdownAt(text, b);
            const start = [plan(1, { content_markdown: text })];
            const merged = mergeWithNext(splitPlan(start, 0, before, after, ids()), 0);
            expect(merged).toHaveLength(1);
            expect(merged[0].content_markdown.trimEnd()).toBe(text.trimEnd());
            expect(merged[0].source_slide_ids).toEqual(start[0].source_slide_ids);
        }
    });
});

describe('addAfter', () => {
    it('adds an empty plan of the default type after plan i', () => {
        const out = addAfter(three(), 0, 'grid', ids());
        expect(out.map(p => p.id)).toEqual(['p1', 'new1', 'p2', 'p3']);
        expect(out[1]).toEqual({ id: 'new1', title: '', slide_type: 'grid', content_markdown: '', source_slide_ids: [], origin: 'edited' });
    });
    it('adds at the start for -1 and at the end after the last', () => {
        expect(addAfter(three(), -1, 'hero', ids())[0].id).toBe('new1');
        expect(addAfter(three(), 2, 'hero', ids()).at(-1)!.id).toBe('new1');
        expect(addAfter([], -1, 'hero', ids())).toHaveLength(1);
    });
});

describe('deletePlan and restorePlan', () => {
    it('restores the exact list', () => {
        for (let i = 0; i < 3; i++) {
            const before = three();
            const { plans, removed } = deletePlan(before, i);
            expect(plans).toHaveLength(2);
            expect(removed).toEqual({ plan: before[i], index: i });
            expect(restorePlan(plans, removed!)).toEqual(before);
        }
    });
    it('deleting what is not there removes nothing', () => {
        expect(deletePlan(three(), 5)).toEqual({ plans: three(), removed: null });
    });
});

describe('setters', () => {
    it('change one field of one plan and mark it edited', () => {
        const base = three();
        expect(setType(base, 1, 'table')[1]).toMatchObject({ slide_type: 'table', origin: 'edited' });
        expect(setTitle(base, 1, 'New')[1].title).toBe('New');
        expect(setContent(base, 1, 'New text')[1].content_markdown).toBe('New text');
        expect(setSources(base, 1, ['a', 'b', 'a'])[1].source_slide_ids).toEqual(['a', 'b']);
        expect(setType(base, 1, 'table')[0]).toBe(base[0]);
        expect(base[1].origin).toBe('synthesized');
    });
    it('toggles a source in the order of the section', () => {
        const order = ['a', 'b', 'c', 'd'];
        expect(toggleSource(['a', 'c'], 'b', order)).toEqual(['a', 'b', 'c']);
        expect(toggleSource(['a', 'b', 'c'], 'b', order)).toEqual(['a', 'c']);
        expect(toggleSource(['a', 'gone'], 'd', order)).toEqual(['a', 'd']);
    });
});

describe('moveUp and moveDown', () => {
    it('swap with the neighbour', () => {
        expect(moveUp(three(), 2).map(p => p.id)).toEqual(['p1', 'p3', 'p2']);
        expect(moveDown(three(), 0).map(p => p.id)).toEqual(['p2', 'p1', 'p3']);
    });
    it('do nothing at the ends', () => {
        expect(moveUp(three(), 0).map(p => p.id)).toEqual(['p1', 'p2', 'p3']);
        expect(moveDown(three(), 2).map(p => p.id)).toEqual(['p1', 'p2', 'p3']);
    });
});

describe('splitMarkdownAt', () => {
    it('reproduces the text when the boundary is one blank line, for every boundary of every text', () => {
        for (const text of TEXTS) {
            const n = markdownBlocks(text).length;
            for (let b = 1; b < n; b++) {
                const [before, after] = splitMarkdownAt(text, b);
                expect(before + '\n\n' + after).toBe(text);
            }
        }
    });
    it('counts a table and a fenced code block as one block each', () => {
        expect(markdownBlocks(`Intro\n\n${TABLE}\n\nOutro`)).toHaveLength(3);
        expect(markdownBlocks('```\na\n\nb\n```\n\nafter')).toHaveLength(2);
        expect(markdownBlocks('~~~\na\n\n```\nb\n~~~\n\nafter')).toHaveLength(2);
    });
    it('keeps a four-backtick fence open past an inner three-backtick line, with its blank line, as one block', () => {
        const text = '````\na\n```\n\nb\n````\n\nafter';
        const blocks = markdownBlocks(text);
        expect(blocks).toHaveLength(2);
        expect(text.slice(blocks[0].start, blocks[0].end)).toBe('````\na\n```\n\nb\n````');
    });
    it('splits a table off whole', () => {
        const [before, after] = splitMarkdownAt(`Intro\n\n${TABLE}\n\nOutro`, 1);
        expect(before).toBe('Intro');
        expect(after).toBe(`${TABLE}\n\nOutro`);
    });
    it('treats more than one blank line as one boundary', () => {
        expect(splitMarkdownAt('a\n\n\n\nb', 1)).toEqual(['a', 'b']);
    });
    it('gives everything and nothing outside the blocks', () => {
        expect(splitMarkdownAt('a\n\nb', 0)).toEqual(['', 'a\n\nb']);
        expect(splitMarkdownAt('a\n\nb', 2)).toEqual(['a\n\nb', '']);
        expect(splitMarkdownAt('', 1)).toEqual(['', '']);
    });
});

describe('no operation changes what it is given', () => {
    it('on frozen lists', () => {
        const base = frozen(three());
        const run = [
            () => splitPlan(base, 1, 'a', 'b', ids()), () => mergeWithNext(base, 0), () => addAfter(base, 0, 'hero', ids()),
            () => deletePlan(base, 1), () => setType(base, 0, 'grid'), () => setTitle(base, 0, 'x'),
            () => setContent(base, 0, 'x'), () => setSources(base, 0, ['z']), () => moveUp(base, 1), () => moveDown(base, 1),
            () => restorePlan(base, { plan: plan(9), index: 1 }), () => mergeWithNext(base, 2), () => moveUp(base, 0),
        ];
        for (const f of run) expect(f).not.toThrow();
        expect(base).toEqual(three());
    });
    it('returns a new list even when it does nothing', () => {
        const base = three();
        expect(mergeWithNext(base, 2)).not.toBe(base);
        expect(moveUp(base, 0)).not.toBe(base);
    });
});

describe('onePlanView', () => {
    it('opens a section as one plan, as the api does', () => {
        const node = { id: 'sec-a', title: 'Truing', target_layout: 'split', content_markdown: 'Text', source_refs: ['x_p1'] };
        expect(onePlanView(node)).toEqual([{ id: 'sec-a/1', title: 'Truing', slide_type: 'split', content_markdown: 'Text',
            source_slide_ids: ['x_p1'], origin: 'synthesized' }]);
        expect(onePlanView({ ...node, target_layout: 'nonsense', content_markdown: undefined })[0])
            .toMatchObject({ slide_type: 'documentary', content_markdown: '' });
    });
});

describe('linesUsed', () => {
    it('counts the lines, or the wrapped lines where the type wraps', () => {
        expect(linesUsed('- a\n\n- b\n## c', null)).toBe(3);
        expect(linesUsed('- ' + 'x'.repeat(25) + '\n- y', 10)).toBe(4);
        expect(linesUsed('', 10)).toBe(0);
    });
    it('does not count a heading, bullet or number marker toward the width of the line', () => {
        expect(linesUsed('- ' + 'x'.repeat(10), 10)).toBe(1);
        expect(linesUsed('# ' + 'x'.repeat(10), 10)).toBe(1);
        expect(linesUsed('1. ' + 'x'.repeat(10), 10)).toBe(1);
    });
});
