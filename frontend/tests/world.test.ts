// e2e/world.json is e2e/world-data.ts as JSON, so the Python tests read the same world the browser tests start from.
// If this fails, rewrite the file:
//
//     WRITE_WORLD=1 npx vitest run tests/world.test.ts
import { readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { worldData } from '../e2e/world-data';

const FILE = path.resolve(__dirname, '../e2e/world.json');
const text = () => JSON.stringify(worldData(), null, 2) + '\n';

describe('the e2e world as JSON', () => {
    it('e2e/world.json is what e2e/world-data.ts makes', () => {
        if (process.env.WRITE_WORLD === '1') writeFileSync(FILE, text());
        expect(
            readFileSync(FILE, 'utf8'),
            'e2e/world.json is out of date. Rewrite it with: WRITE_WORLD=1 npx vitest run tests/world.test.ts'
        ).toBe(text());
    });
});
