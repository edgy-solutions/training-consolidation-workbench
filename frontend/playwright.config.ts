import { defineConfig, devices } from '@playwright/test';

// The tests drive the production build (dist/), served by `vite preview`.
// E2E_DIST lets the break-check runner serve a build of deliberately broken source.
const PORT = Number(process.env.E2E_PORT ?? 4317);
const DIST = process.env.E2E_DIST ?? 'dist';

export default defineConfig({
    testDir: 'e2e',
    testMatch: '**/*.spec.ts',
    outputDir: 'node_modules/.e2e/results',
    fullyParallel: true,
    forbidOnly: !!process.env.CI,
    retries: 0,
    workers: 4,
    timeout: 30_000,
    expect: { timeout: 7_000 },
    reporter: [['list']],
    use: {
        ...devices['Desktop Chrome'],
        baseURL: `http://127.0.0.1:${PORT}`,
        viewport: { width: 1600, height: 1200 },
        trace: 'retain-on-failure',
    },
    webServer: {
        command: `npx vite preview --host 127.0.0.1 --port ${PORT} --strictPort --outDir ${DIST}`,
        url: `http://127.0.0.1:${PORT}/index.html`,
        reuseExistingServer: false,
        timeout: 60_000,
    },
});
