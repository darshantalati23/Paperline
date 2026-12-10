import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { Navigate, useLocation } from 'react-router';
import { api } from '@/lib/api';
import { clearLocalAttemptData, syncLocalDataOwner } from '@/lib/localData';
import type { Role, User } from '@/lib/types';
import { Loading } from '@/components/ui';

/**
 * Current-user state. The server session is the source of truth; the role
 * shown here only decides which screens to render — every permission is
 * enforced again by the API.
 */

interface AuthState {
  user: User | null;
  ready: boolean;
  login: (email: string, password: string) => Promise<User>;
  register: (data: { email: string; password: string; display_name?: string }) => Promise<User>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);

  const refresh = useCallback(async () => {
    try {
      const data = await api.get<{ user: User | null }>('/api/auth/me');
      syncLocalDataOwner(data.user ? data.user.id : null);
      setUser(data.user);
    } catch {
      setUser(null);
    } finally {
      setReady(true);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const value = useMemo<AuthState>(
    () => ({
      user,
      ready,
      refresh,
      async login(email, password) {
        const u = await api.post<User>('/api/auth/login', { email, password });
        syncLocalDataOwner(u.id); // a different person signing in must not inherit local attempt data
        setUser(u);
        return u;
      },
      async register(data) {
        const u = await api.post<User>('/api/auth/register', data);
        syncLocalDataOwner(u.id);
        setUser(u);
        return u;
      },
      async logout() {
        try {
          await api.post('/api/auth/logout');
        } finally {
          clearLocalAttemptData();
          syncLocalDataOwner(null);
          setUser(null);
        }
      },
    }),
    [user, ready, refresh],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>');
  return ctx;
}

export function homePathFor(role: Role): string {
  return role === 'admin' ? '/admin' : '/exams';
}

/** Route guard: requires a signed-in user with the given role. */
export function RequireRole({ role, children }: { role: Role; children: ReactNode }) {
  const { user, ready } = useAuth();
  const location = useLocation();
  if (!ready) return <Loading />;
  if (!user) return <Navigate to={`/login?next=${encodeURIComponent(location.pathname)}`} replace />;
  if (user.role !== role) return <Navigate to={homePathFor(user.role)} replace />;
  return <>{children}</>;
}
