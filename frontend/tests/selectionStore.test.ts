// Which courses are ticked for the outline.
import { beforeEach, describe, expect, it } from 'vitest';
import { useSelectionStore } from '../src/stores/selectionStore';

const selected = () => [...useSelectionStore.getState().selectedSourceIds].sort();

beforeEach(() => useSelectionStore.getState().clearSelection());

describe('course selection', () => {
    it('ticks a course, and unticks it on the second press', () => {
        const { toggleSelection, isSelected } = useSelectionStore.getState();
        toggleSelection('course-bread');
        expect(isSelected('course-bread')).toBe(true);
        toggleSelection('course-bread');
        expect(isSelected('course-bread')).toBe(false);
        expect(selected()).toEqual([]);
    });

    it('adds several at once without doubling one already ticked', () => {
        const s = useSelectionStore.getState();
        s.toggleSelection('course-bread');
        s.selectMultiple(['course-bread', 'course-bike']);
        expect(selected()).toEqual(['course-bike', 'course-bread']);
    });

    it('removes only the named courses', () => {
        const s = useSelectionStore.getState();
        s.selectMultiple(['course-bread', 'course-bike', 'course-plants']);
        s.deselectMultiple(['course-bike', 'course-unknown']);
        expect(selected()).toEqual(['course-bread', 'course-plants']);
    });

    it('clears everything', () => {
        const s = useSelectionStore.getState();
        s.selectMultiple(['course-bread', 'course-bike']);
        s.clearSelection();
        expect(selected()).toEqual([]);
    });

    it('gives a new set on every change, so the page redraws', () => {
        const before = useSelectionStore.getState().selectedSourceIds;
        useSelectionStore.getState().toggleSelection('course-bread');
        expect(useSelectionStore.getState().selectedSourceIds).not.toBe(before);
    });
});
