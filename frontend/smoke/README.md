# Smoke test for a trial install

A short check that an install runs the 0.1.17 UI and api, and that the faults fixed since 0.1.14 do not appear on a real project. It takes about a minute after you log in.

**It changes nothing.** Every request the page makes to the api goes through a guard first:

- a GET to a route on the read list in `smoke.spec.ts` goes through;
- so do the two POST routes the api lists as read-only (they look up source images); `/source/search`, a vector search, is refused;
- any other request is refused before it leaves the browser.

So nothing is written, even on a build that still has the faults. The smoke test calls no model and starts no ingest. The concept search is left out on purpose, because it is a vector search.

## What it checks

| Test | Check | Fixed in |
| --- | --- | --- |
| A | The UI bundle is the 0.1.17 one: it contains the table block | 0.1.17 |
| A | The api answers its health route | |
| B | The named project opens | |
| B | Opening it makes no write at all | 0.1.17 |
| B | Every section whose stored text holds a markdown table shows a table | 0.1.17 |
| B | The parking lot shows as "Parking Lot", not "AI Suggestion" | 0.1.15 |
| B | The api's synthesis preview has the field for the failure reason | 0.1.17 |

**Not checked here:** synthesizing a section, in two cases:
- over existing text, the new text shows;
- on a failure, the button comes back with the reason.

Both need a model call. The end-to-end tests cover them (C4, C5), and a person can try them by hand on the trial.

If the project has no section with a table, or no parking lot, that check is skipped and the report lists it under "not checked". To give it a table, a person can paste one into a section in the editor's markdown view before the run.

## Running it against an install

You need Node 22, and Playwright's Chromium, installed once with `npx playwright install chromium`. In `frontend/`:

```
npm ci
SMOKE_URL=<address of the workbench page> SMOKE_PROJECT_ID=<project id> npm run smoke
```

In PowerShell, set the two variables first: `$env:SMOKE_URL = '...'; $env:SMOKE_PROJECT_ID = '...'`, then run `npm run smoke`.

- **The project id:** open the project in the workbench as usual. Then, in the browser's developer console, run `JSON.parse(localStorage['workbench-storage']).state.projectId`.
- **Logging in:** a browser window opens. Log in when it asks; the smoke test waits up to about six minutes. It keeps no trace, screenshot or video, so the login session is not written to disk.

The run passes when tests A and B both pass. A failed step names what it saw, for example the write the page tried, or the section whose table did not show.

## How CI checks the smoke test

`SMOKE_FAKE=1 npm run smoke` runs it headless against the local build (`dist/`, or `E2E_DIST`), with the end-to-end tests' fake api. In that run, one section holds a table and the parking lot is as the generator stores it. It passes on 0.1.17. On the 0.1.16 build it fails three ways: the bundle has no table block, opening the project tries `PUT /draft/node/content` (refused by the guard, so nothing is sent), and the table does not show. The fake api always reports a failure reason, so in this mode the preview check proves only that the page can ask; against an install it checks the real api.
