import { NavLink, Outlet, useNavigate } from 'react-router';
import { Wordmark } from '@/components/ui';
import { useAuth } from '@/features/auth/AuthContext';

/**
 * Application shells. The live examination console deliberately uses none
 * of these: during an attempt normal navigation is hidden.
 */

function UserMenu() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  if (!user) return null;
  return (
    <div className="ml-auto flex shrink-0 items-center gap-3 text-sm">
      <span className="hidden lg:inline text-soft" title={user.email}>
        {user.display_name}
        {user.role === 'admin' && <span className="text-mute"> · administrator</span>}
      </span>
      <button
        type="button"
        className="btn btn-sm"
        onClick={async () => {
          await logout();
          navigate('/login', { replace: true });
        }}
      >
        Sign out
      </button>
    </div>
  );
}

/** Student workspace: compact top navigation, centred content column. */
export function StudentLayout() {
  return (
    <div className="min-h-screen">
      <nav className="app-nav" aria-label="Main">
        <NavLink to="/exams" className="text-forest no-underline shrink-0">
          <Wordmark collapseOnMobile />
        </NavLink>
        <div className="app-nav-links">
          <NavLink to="/exams" className="nav-link" end={false}>
            Examinations
          </NavLink>
          <NavLink to="/results" className="nav-link">
            Results
          </NavLink>
          <NavLink to="/history" className="nav-link">
            History
          </NavLink>
          <NavLink to="/learning" className="nav-link">
            Notebook
          </NavLink>
        </div>
        <UserMenu />
      </nav>
      <main className="app-main">
        <Outlet />
      </main>
    </div>
  );
}

/** Shorter link text on phones so all four destinations fit without hidden scrolling (the full name stays the accessible name). */
function NavText({ long, short }: { long: string; short: string }) {
  return (
    <>
      <span className="max-[479px]:hidden">{long}</span>
      <span className="hidden max-[479px]:inline" aria-hidden="true">{short}</span>
    </>
  );
}

/** Admin studio: same restrained bar with authoring destinations. */
export function AdminLayout() {
  return (
    <div className="min-h-screen flex flex-col">
      <nav className="app-nav" aria-label="Administration">
        <NavLink to="/admin" className="text-forest no-underline shrink-0" end>
          <Wordmark collapseOnMobile />
        </NavLink>
        {/* Links scroll horizontally inside the bar on narrow screens, so the
            page itself never overflows and Sign out stays reachable. */}
        <div className="app-nav-links">
          <NavLink to="/admin" className="nav-link" end aria-label="Examinations">
            <NavText long="Examinations" short="Exams" />
          </NavLink>
          <NavLink to="/admin/questions" className="nav-link" aria-label="Question bank">
            <NavText long="Question bank" short="Questions" />
          </NavLink>
          <NavLink to="/admin/presets" className="nav-link" aria-label="Grading presets">
            <NavText long="Grading presets" short="Presets" />
          </NavLink>
          <NavLink to="/admin/imports" className="nav-link">
            Imports
          </NavLink>
        </div>
        <UserMenu />
      </nav>
      <div className="flex-1 min-h-0">
        <Outlet />
      </div>
    </div>
  );
}

/** Centred content wrapper for admin pages that are not full-width workspaces. */
export function AdminPage({ children, wide = false }: { children: React.ReactNode; wide?: boolean }) {
  return <main className={wide ? 'px-4 py-5 sm:px-6' : 'app-main'}>{children}</main>;
}
