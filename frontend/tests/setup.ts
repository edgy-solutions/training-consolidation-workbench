import { afterEach } from 'vitest';
import { cleanup } from '@testing-library/react';

// jsdom has no layout, so the scroll helpers the components call don't exist there.
Element.prototype.scrollIntoView = () => {};

afterEach(() => {
    cleanup();
    localStorage.clear();
});
