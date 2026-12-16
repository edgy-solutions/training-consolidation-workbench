import { defineConfig, devices } from '@playwright/test';

// The smoke test for a trial install. See smoke/README.md.
// SMOKE_FAKE=1 runs it against the local build and the tests' fake api, which is how CI checks the
// smoke test itself. Otherwise SMOKE_URL names the install, and a person logs in in the window it opens.
const FAKE = process.env.SMOKE_FAKE === '1';
const PORT = Number(process.env.SMOKE_PORT ?? 4319);
const DIST = process.env.E2E_DIST ?? 'dist';
const URL = FAKE ? `http://127.0.0.1:${PORT}` : process.env.SMOKE_URL?.replace(/\/+$/, '');
if (!URL) throw new Error('Set SMOKE_URL to the address of the workbench page, or SMOKE_FAKE=1 to run against the local build.');

export default defineConfig({
    testDir: 'smoke',
    testMatch: '**/*.spec.ts',
    outputDir: 'node_modules/.smoke/results',
    fullyParallel: false,
    workers: 1,
    retries: 0,
    // Against an install, the first test waits for a person to log in.
    timeout: FAKE ? 60_000 : 420_000,
    expect: { timeout: FAKE ? 7_000 : 30_000 },
    reporter: [['list']],
    use: {
        ...devices['Desktop Chrome'],
        baseURL: URL,
        viewport: { width: 1600, height: 1200 },
        headless: FAKE,
        // Against an install, keep no trace, video or screenshot: they would hold the login session.
        trace: FAKE ? 'retain-on-failure' : 'off',
        screenshot: 'off',
        video: 'off',
    },
    webServer: FAKE ? {
        command: `npx vite preview --host 127.0.0.1 --port ${PORT} --strictPort --outDir ${DIST}`,
        url: `${URL}/index.html`,
        reuseExistingServer: false,
        timeout: 60_000,
    } : undefined,
});
