import { useId, useState, type ReactNode } from 'react';

/**
 * A chart paired with its data table. The table is always in the DOM (visually
 * hidden until requested) so assistive technology reads the numbers, while the
 * graphic itself is hidden from it to avoid an unreadable SVG.
 */
export function ChartWithTable({
  title,
  description,
  chart,
  table,
}: {
  title: string;
  description: string;
  chart: ReactNode;
  table: ReactNode;
}) {
  const [showTable, setShowTable] = useState(false);
  const tableId = useId();
  return (
    <figure className="stu-figure">
      <figcaption className="flex flex-wrap items-baseline justify-between gap-2">
        <span>
          <span className="stu-figure-title">{title}</span>
          <span className="block text-xs text-mute">{description}</span>
        </span>
        <button
          type="button"
          className="btn btn-sm"
          aria-pressed={showTable}
          aria-controls={tableId}
          onClick={() => setShowTable((v) => !v)}
        >
          {showTable ? 'Show chart' : 'Show as table'}
        </button>
      </figcaption>
      {!showTable && (
        <div className="stu-chart" aria-hidden="true">
          {chart}
        </div>
      )}
      <div id={tableId} className={showTable ? 'table-wrap mt-2' : 'sr-only'}>
        {table}
      </div>
    </figure>
  );
}
