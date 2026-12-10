import { DndContext, DragOverlay, useSensor, useSensors, MouseSensor, TouchSensor, pointerWithin } from '@dnd-kit/core';
import type { DragEndEvent } from '@dnd-kit/core';
import { Panel, PanelGroup, PanelResizeHandle } from 'react-resizable-panels';
import { Toaster } from 'sonner';
import { TopBar } from './components/TopBar';
import { SourceBrowser } from './components/SourceBrowser';
import { ConsolidationCanvas } from './components/ConsolidationCanvas';
import { SlideInspector } from './components/SlideInspector';
import { StagingArea } from './components/StagingArea';
import { useAppStore } from './store';
import type { SourceSlide } from './api';
import { useEffect, useState } from 'react';
import { AuthProvider } from './auth/AuthProvider';
import { RequireAuth } from './auth/RequireAuth';

// Component to handle project loading AFTER auth is confirmed
const ProjectLoader = () => {
  const { createProjectIfNeeded, discipline } = useAppStore();
  useEffect(() => {
    createProjectIfNeeded();
  }, [discipline, createProjectIfNeeded]);
  return null;
};

function App() {
  const { discipline, setDiscipline, projectId, setProjectId, mapSlideToNode, stagingMode, outlineNotice, setOutlineNotice } = useAppStore();
  const [activeDragSlide, setActiveDragSlide] = useState<SourceSlide | null>(null);

  const sensors = useSensors(
    useSensor(MouseSensor, { activationConstraint: { distance: 10 } }),
    useSensor(TouchSensor)
  );

  const handleDragStart = (event: any) => {
    if (event.active.data.current?.slide) {
      setActiveDragSlide(event.active.data.current.slide);
    }
  };

  const handleDragEnd = async (event: DragEndEvent) => {
    const { active, over } = event;

    if (!over) {
      setActiveDragSlide(null);
      return;
    }

    // Handle Sortable reordering within canvas
    if (active.data.current?.sortable) {
      // The section holding both slides reorders itself and saves the order (SynthBlock)
      const event = new CustomEvent('slide-reorder', { detail: { activeId: active.id, overId: over.id } });
      window.dispatchEvent(event);
      setActiveDragSlide(null);
      return;
    }

    // Handle Drop from Source Browser to Canvas Target
    // Use 'over' directly as we know SynthBlock sets 'data'
    const overData = over.data.current;

    if (overData) {
      let targetNodeId = null;

      if (overData.type === 'target') {
        targetNodeId = overData.node.id;
      } else if (overData.type === 'sortable-item') {
        // Dropped onto an existing item in the list
        targetNodeId = overData.node.id;
      }

      // Try to get slide from active data, or fallback to activeDragSlide state
      const slide = active.data.current?.slide || activeDragSlide;

      if (targetNodeId && slide) {
        try {
          // Get fresh node from store using getState() to bypass any React closure staleness
          const currentStructure = useAppStore.getState().structure;
          const freshNode = currentStructure.find(n => n.id === targetNodeId);
          const currentSlides = freshNode?.source_refs || [];

          // Create new list, ensuring uniqueness
          const newSlides = Array.from(new Set([...currentSlides, slide.id]));

          await mapSlideToNode(targetNodeId, newSlides);
        } catch (err) {
          console.error("Error mapping slide:", err);
        }
      }
    }

    setActiveDragSlide(null);
  };

  return (
    <div className="h-screen flex flex-col">
      <Toaster richColors position="bottom-right" />
      <AuthProvider>
        <RequireAuth>
          <ProjectLoader />
          <DndContext
            sensors={sensors}
            onDragStart={handleDragStart}
            onDragEnd={handleDragEnd}
            collisionDetection={pointerWithin}
          >
            {/* Top Bar */}
            <TopBar discipline={discipline} setDiscipline={setDiscipline} />

            {/* Main Content Area - Three Resizable Panes */}
            <div className="flex-1 overflow-hidden">
              <PanelGroup direction="horizontal">

                {/* Left Pane: Source Browser (20%) */}
                <Panel defaultSize={20} minSize={15} className="bg-white border-r border-slate-200 relative">
                  <SourceBrowser discipline={discipline} />
                </Panel>

                <PanelResizeHandle className="w-1 bg-slate-200 hover:bg-brand-teal transition-colors cursor-col-resize" />

                {/* Center Pane: Staging Area or Consolidation Canvas (50%) */}
                <Panel defaultSize={50} minSize={30} className="bg-slate-50">
                  {stagingMode ? (
                    <StagingArea />
                  ) : (
                    <div className="flex flex-col h-full">
                      {outlineNotice && (
                        <div className="flex items-start justify-between gap-3 bg-emerald-50 border-b border-emerald-200 px-4 py-2 text-sm text-emerald-900">
                          <span>{outlineNotice}</span>
                          <button onClick={() => setOutlineNotice(null)} className="text-emerald-700 hover:text-emerald-900" aria-label="Dismiss">x</button>
                        </div>
                      )}
                      <div className="flex-1 min-h-0">
                        <ConsolidationCanvas
                          projectId={projectId}
                          setProjectId={setProjectId}
                          discipline={discipline}
                        />
                      </div>
                    </div>
                  )}
                </Panel>

                <PanelResizeHandle className="w-1 bg-slate-200 hover:bg-brand-teal transition-colors cursor-col-resize" />

                {/* Right Pane: Preview & Synthesis (30%) */}
                <Panel defaultSize={30} minSize={20} className="bg-white border-l border-slate-200">
                  <SlideInspector />
                </Panel>

              </PanelGroup>
            </div>

            <DragOverlay>
              {activeDragSlide ? (
                <div className="w-64 bg-white p-2 rounded shadow-xl border border-brand-teal opacity-90 rotate-3 cursor-grabbing pointer-events-none">
                  <div className="font-bold text-xs mb-1">Adding Slide...</div>
                  <div className="text-xs text-slate-600 truncate">{activeDragSlide.id}</div>
                </div>
              ) : null}
            </DragOverlay>
          </DndContext>
        </RequireAuth>
      </AuthProvider>
    </div>
  );
}

export default App;
