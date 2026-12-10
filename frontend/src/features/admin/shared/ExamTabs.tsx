import { NavLink } from 'react-router';

/**
 * Secondary navigation for one examination in the admin studio. Shared by
 * the authoring pages (build, settings, summary) and the operations pages
 * (monitor, results) so every exam screen has the same place for these links.
 */
const TABS = [
  { to: 'build', label: 'Paper' },
  { to: 'settings', label: 'Settings' },
  { to: 'summary', label: 'Summary' },
  { to: 'monitor', label: 'Monitor' },
  { to: 'results', label: 'Results' },
  { to: 'grading', label: 'Grading' },
  { to: 'analytics', label: 'Analytics' },
] as const;

export function ExamTabs({ examId, title, status }: { examId: string; title: string; status?: string }) {
  return (
    <div className="border-b border-line bg-sheet">
      <div className="flex flex-wrap items-center gap-x-5 gap-y-1 px-4 sm:px-6 pt-3">
        <div className="min-w-0 basis-full sm:basis-auto">
          <NavLink to="/admin" className="text-xs text-mute no-underline hover:underline">
            Examinations
          </NavLink>
          <div className="flex items-center gap-2 min-w-0">
            <h1 className="text-lg truncate" title={title}>
              {title}
            </h1>
            {status && <span className={`tag ${status === 'published' ? 'tag-forest' : status === 'closed' ? '' : 'tag-warning'}`}>{status}</span>}
          </div>
        </div>
      </div>
      <nav className="flex gap-4 overflow-x-auto px-4 sm:px-6" aria-label="Examination">
        {TABS.map((t) => (
          <NavLink
            key={t.to}
            to={`/admin/exams/${examId}/${t.to}`}
            className={({ isActive }) =>
              `py-2 text-sm font-medium no-underline border-b-2 shrink-0 ${
                isActive ? 'border-forest text-forest' : 'border-transparent text-soft hover:text-ink'
              }`
            }
          >
            {t.label}
          </NavLink>
        ))}
        <NavLink
          to={`/admin/exams/${examId}/preview`}
          className="py-2 text-sm font-medium no-underline border-b-2 border-transparent text-soft hover:text-ink shrink-0"
        >
          Preview
        </NavLink>
      </nav>
    </div>
  );
}
