/** Vertical list reorderable by drag or keyboard (dnd-kit). Rows still offer Move up/down buttons. */
import type { ReactNode } from 'react';
import {
  DndContext, KeyboardSensor, PointerSensor, closestCenter, useSensor, useSensors, type DragEndEvent,
} from '@dnd-kit/core';
import {
  SortableContext, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy,
} from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import { Icon, ICONS, arrayMove } from './common';

function Row<T extends { id: string }>({
  item, index, render, noun,
}: { item: T; index: number; render: (item: T, index: number, handle: ReactNode) => ReactNode; noun: string }) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: item.id });
  const handle = (
    <button
      type="button"
      className="au-handle"
      aria-label={`Reorder ${noun} ${index + 1}. Press space to lift, arrow keys to move.`}
      {...attributes}
      {...listeners}
    >
      <Icon d={ICONS.grip} />
    </button>
  );
  return (
    <div ref={setNodeRef} style={{ transform: CSS.Transform.toString(transform), transition }} className={isDragging ? 'au-dragging' : ''}>
      {render(item, index, handle)}
    </div>
  );
}

export function SortableList<T extends { id: string }>({
  items, onReorder, render, noun, className = 'grid gap-2',
}: {
  items: T[];
  onReorder: (next: T[]) => void;
  render: (item: T, index: number, handle: ReactNode) => ReactNode;
  noun: string;
  className?: string;
}) {
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const onDragEnd = ({ active, over }: DragEndEvent) => {
    if (!over || active.id === over.id) return;
    const from = items.findIndex((i) => i.id === active.id);
    const to = items.findIndex((i) => i.id === over.id);
    if (from >= 0 && to >= 0) onReorder(arrayMove(items, from, to));
  };
  const name = (id: unknown) => `${noun} ${items.findIndex((i) => i.id === id) + 1}`;
  return (
    <DndContext
      sensors={sensors}
      collisionDetection={closestCenter}
      onDragEnd={onDragEnd}
      accessibility={{
        announcements: {
          onDragStart: ({ active }) => `Picked up ${name(active.id)}.`,
          onDragOver: ({ active, over }) => (over ? `${name(active.id)} is over position ${items.findIndex((i) => i.id === over.id) + 1}.` : ''),
          onDragEnd: ({ active, over }) => (over ? `Dropped ${noun} at position ${items.findIndex((i) => i.id === over.id) + 1} of ${items.length}.` : `${name(active.id)} returned.`),
          onDragCancel: ({ active }) => `Cancelled moving ${name(active.id)}.`,
        },
        screenReaderInstructions: { draggable: `To reorder, press space on the handle, use the arrow keys, then press space again to drop.` },
      }}
    >
      <SortableContext items={items.map((i) => i.id)} strategy={verticalListSortingStrategy}>
        <div className={className}>
          {items.map((item, index) => (
            <Row key={item.id} item={item} index={index} render={render} noun={noun} />
          ))}
        </div>
      </SortableContext>
    </DndContext>
  );
}
