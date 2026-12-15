// Labels and links: small rules that decide what a person reads and whether an image loads.
import { describe, expect, it } from 'vitest';
import { API_URL, assetSrc, courseSubtitle, courseTooltip, formulaLink, slideLabel } from '../src/api';
import { conceptKey, displayCasing, mergeByCase } from '../src/conceptCase';
import { formulaFromUrl, hasFormulaLinks, placeholderFromUrl, resolveFormulaLinks } from '../src/assetPlaceholders';

describe('asset links', () => {
    it('points an api-relative path at the api, which may not be the host of the page', () => {
        expect(assetSrc('/source/fixture-asset/x.png')).toBe(`${API_URL}/source/fixture-asset/x.png`);
    });

    it('leaves a full address and a missing one alone', () => {
        expect(assetSrc('https://store.example/x.png')).toBe('https://store.example/x.png');
        expect(assetSrc(undefined)).toBeUndefined();
    });
});

describe('slide and course labels', () => {
    it('uses the number of the deck when the api sent one', () => {
        expect(slideLabel('bake_p7', 3)).toBe('Slide 3');
    });

    it('falls back to the page in the id, then to the id', () => {
        expect(slideLabel('bake_p7')).toBe('Slide 7');
        expect(slideLabel('loose-slide')).toBe('Slide loose-slide');
    });

    it('tells same-titled courses apart by file and version', () => {
        expect(courseSubtitle({ filename: 'bread.pptx', version: '2.0' })).toBe('bread.pptx · v2.0');
        expect(courseSubtitle({ filename: 'bread.pptx' })).toBe('bread.pptx');
        expect(courseSubtitle({ version: '2.0' })).toBe('v2.0');
        expect(courseSubtitle({})).toBeNull();
    });

    it('puts the short id under the title in the tooltip', () => {
        expect(courseTooltip('Bread', 'sha256:0123456789abcdef0000')).toBe('Bread\n0123456789ab');
    });
});

describe('formula links', () => {
    it('encodes brackets so the markdown link around the formula stays whole', () => {
        expect(formulaLink('f(x)')).toBe('/source/formula.png?tex=f%28x%29');
    });

    it('points stored formula links at the api, in markdown and in an img tag', () => {
        const stored = '![f](/source/formula.png?tex=a%2Bb) and <img src="/source/formula.png?tex=c">';
        expect(hasFormulaLinks(stored)).toBe(true);
        expect(resolveFormulaLinks(stored)).toBe(
            `![f](${API_URL}/source/formula.png?tex=a%2Bb) and <img src="${API_URL}/source/formula.png?tex=c">`);
    });

    it('turns a displayed formula address back into the stored link', () => {
        expect(formulaFromUrl(`${API_URL}/source/formula.png?tex=a%2Bb`)).toBe('/source/formula.png?tex=a%2Bb');
        expect(formulaFromUrl(`${API_URL}/source/formula.png`)).toBeNull();
        expect(formulaFromUrl(`${API_URL}/source/other.png?tex=a`)).toBeNull();
    });
});

describe('image placeholders', () => {
    it('turns a signed asset address back into its stored placeholder', () => {
        expect(placeholderFromUrl(`${API_URL}/source/fixture-asset/0123456789ab--figure-1.png?sig=abc`))
            .toBe('{{0123456789ab--figure-1.png}}');
    });

    it('gives nothing for an address that is not a deck image', () => {
        expect(placeholderFromUrl(`${API_URL}/source/fixture-asset/not-a-deck-image.png`)).toBeNull();
        expect(placeholderFromUrl('https://store.example/picture.png')).toBeNull();
    });
});

describe('concept names that differ only by case', () => {
    it('treats case and spacing variants as one concept', () => {
        expect(conceptKey('  Oven   Spring ')).toBe('oven spring');
    });

    it('shows the most common spelling, the first seen on a tie', () => {
        expect(displayCasing(['oven spring', 'Oven Spring', 'Oven Spring'])).toBe('Oven Spring');
        expect(displayCasing(['oven spring', 'Oven Spring'])).toBe('oven spring');
    });

    it('merges variants in first-seen order and keeps the highest known salience', () => {
        const merged = mergeByCase([
            { name: 'Oven Spring', salience: 0.2 },
            { name: 'Proofing', salience: null },
            { name: 'oven spring', salience: 0.9 },
            { name: 'Oven Spring', salience: null },
        ]);
        expect(merged).toEqual([{ name: 'Oven Spring', salience: 0.9 }, { name: 'Proofing', salience: null }]);
    });
});
