import {
  DndContext,
  KeyboardSensor,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
  type DragEndEvent,
} from '@dnd-kit/core';
import { SortableContext, arrayMove, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import { Markdown } from '@/components/Markdown';
import type { OrderingDefinition } from '@/lib/types';
import type { InputProps } from './types';

/**
 * Sortable list. Keyboard: focus a drag handle, Space to lift, arrows to move,
 * Space to drop. Move up/Move down buttons offer the same without dragging.
 * An untouched list is NOT an answer: the scrambled order is only a starting
 * point until the student reorders it or chooses "Use this order".
 */
export function OrderingInput({ question, payload, disabled, onChange }: InputProps) {
  const def = question.definition as OrderingDefinition;
  const defaultOrder = def.items.map((i) => i.id);
  const saved = payload && 'order' in payload ? payload.order : null;
  const valid = saved && saved.length === defaultOrder.length && defaultOrder.every((id) => saved.includes(id));
  const order = valid ? saved! : defaultOrder;
  const answered = !!valid;
  const byId = new Map(def.items.map((i) => [i.id, i]));

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  function move(from: number, to: number) {
    if (to < 0 || to >= order.length || disabled) return;
    onChange({ order: arrayMove(order, from, to) });
  }

  function onDragEnd(e: DragEndEvent) {
    if (!e.over || e.active.id === e.over.id) return;
    move(order.indexOf(String(e.active.id)), order.indexOf(String(e.over.id)));
  }

  return (
    <div>
      {!answered && (
        <p className="cbt-hint" style={{ marginBottom: 10 }}>
          This order has not been saved as your answer. Rearrange the items, or{' '}
          <button type="button" className="cbt-mini" disabled={disabled} onClick={() => onChange({ order })}>
            Use this order as my answer
          </button>
        </p>
      )}
      <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
        <SortableContext items={order} strategy={verticalListSortingStrategy}>
          <ol className="cbt-order" aria-label="Items to arrange in order">
            {order.map((id, idx) => (
              <SortableRow
                key={id}
                id={id}
                index={idx}
                total={order.length}
                content={byId.get(id)?.content_md ?? ''}
                disabled={disabled}
                onMove={(to) => move(idx, to)}
              />
            ))}
          </ol>
        </SortableContext>
      </DndContext>
    </div>
  );
}

function SortableRow(props: { id: string; index: number; total: number; content: string; disabled: boolean; onMove: (to: number) => void }) {
  const { id, index, total, content, disabled, onMove } = props;
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id, disabled });
  return (
    <li
      ref={setNodeRef}
      className={`cbt-order-item ${isDragging ? 'is-dragging' : ''}`}
      style={{ transform: CSS.Transform.toString(transform), transition }}
    >
      <button
        type="button"
        className="cbt-mini cbt-handle"
        aria-label={`Drag item ${index + 1} of ${total} to reorder`}
        disabled={disabled}
        {...attributes}
        {...listeners}
      >
        <span aria-hidden="true">⠿</span>
      </button>
      <span className="cbt-order-pos" aria-hidden="true">{index + 1}</span>
      <div className="cbt-order-body"><Markdown source={content} /></div>
      <div className="cbt-order-btns">
        <button type="button" className="cbt-mini" disabled={disabled || index === 0} onClick={() => onMove(index - 1)} aria-label={`Move item ${index + 1} up`}>
          Up
        </button>
        <button type="button" className="cbt-mini" disabled={disabled || index === total - 1} onClick={() => onMove(index + 1)} aria-label={`Move item ${index + 1} down`}>
          Down
        </button>
      </div>
    </li>
  );
}
