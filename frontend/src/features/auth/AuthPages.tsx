import { useState, type FormEvent, type InputHTMLAttributes, type ReactNode } from 'react';
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router';
import { ApiError, errorMessage } from '@/lib/api';
import { Field, TextField, Wordmark } from '@/components/ui';
import { homePathFor, useAuth } from './AuthContext';
import './auth.css';

/** Only follow `next` to an internal path (prevents open redirects). */
function safeNext(next: string | null): string | null {
  return next && next.startsWith('/') && !next.startsWith('//') ? next : null;
}

/** Heights (in a 1200x800 canvas) of the animated ruled lines. */
const LINES = [90, 200, 310, 420, 530, 640, 740];

function PaperLines() {
  return (
    <svg className="auth-lines" viewBox="0 0 1200 800" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
      {LINES.map((y, i) => {
        const bend = i % 2 ? -60 : 60;
        const d = `M-20 ${y} C 280 ${y - bend}, 480 ${y + bend}, 700 ${y} S 1040 ${y - bend}, 1220 ${y}`;
        return (
          <g key={y}>
            <path className="auth-rule" d={d} pathLength={100} style={{ animationDelay: `${i * 0.15}s` }} />
            <path className="auth-ink" d={d} pathLength={100} style={{ animationDelay: `${-i * 2.3}s` }} />
          </g>
        );
      })}
    </svg>
  );
}

function AuthFrame({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="relative min-h-screen overflow-hidden flex flex-col items-center px-4 pt-[10vh] pb-10">
      <PaperLines />
      <div className="auth-logo relative text-forest mb-7">
        <Wordmark large />
      </div>
      <div className="auth-card panel relative w-full max-w-[380px] p-6">
        <h1 className="text-xl mb-4">{title}</h1>
        {children}
      </div>
    </div>
  );
}

/** Password input with an eye button that shows or hides what was typed. */
function PasswordField({ label, error, ...rest }: { label: string; error?: string } & InputHTMLAttributes<HTMLInputElement>) {
  const [shown, setShown] = useState(false);
  return (
    <Field label={label} error={error}>
      {({ id, describedBy, invalid }) => (
        <div className="relative">
          <input
            id={id}
            className="input !pr-10"
            aria-describedby={describedBy}
            aria-invalid={invalid || undefined}
            type={shown ? 'text' : 'password'}
            autoCapitalize="none"
            spellCheck={false}
            {...rest}
          />
          <button
            type="button"
            className="absolute inset-y-0 right-0 w-10 flex items-center justify-center cursor-pointer text-mute hover:text-forest"
            aria-label={shown ? 'Hide password' : 'Show password'}
            aria-controls={id}
            onClick={() => setShown((s) => !s)}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" aria-hidden="true">
              <path d="M2 12s3.5-6.5 10-6.5S22 12 22 12s-3.5 6.5-10 6.5S2 12 2 12z" />
              <circle cx="12" cy="12" r="3" />
              {shown && <path d="M4 4l16 16" />}
            </svg>
          </button>
        </div>
      )}
    </Field>
  );
}

export function LoginPage() {
  const { user, login } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (user) return <Navigate to={safeNext(params.get('next')) ?? homePathFor(user.role)} replace />;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const u = await login(email.trim(), password);
      navigate(safeNext(params.get('next')) ?? homePathFor(u.role), { replace: true });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthFrame title="Sign in">
      <form onSubmit={onSubmit} className="flex flex-col gap-3" noValidate>
        <TextField
          label="Email"
          type="email"
          autoComplete="username"
          inputMode="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          required
        />
        <PasswordField
          label="Password"
          autoComplete="current-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          required
        />
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        <button type="submit" className="btn btn-primary mt-1" disabled={busy || !email || !password}>
          {busy ? 'Signing in…' : 'Sign in'}
        </button>
      </form>
      <p className="mt-4 text-sm text-soft">
        New student? <Link to="/register">Create an account</Link>
      </p>
    </AuthFrame>
  );
}

export function RegisterPage() {
  const { user, register } = useAuth();
  const navigate = useNavigate();
  const [form, setForm] = useState({ email: '', display_name: '', password: '', confirm: '' });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);

  if (user) return <Navigate to={homePathFor(user.role)} replace />;

  const set = (key: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    const next: Record<string, string> = {};
    if (form.password !== form.confirm) next.confirm = 'Passwords do not match.';
    if (form.password.length < 8) next.password = 'Use at least 8 characters.';
    setErrors(next);
    if (Object.keys(next).length) return;
    setBusy(true);
    try {
      await register({ email: form.email.trim(), display_name: form.display_name.trim(), password: form.password });
      navigate('/exams', { replace: true });
    } catch (err) {
      if (err instanceof ApiError && err.code === 'email_taken') setErrors({ email: err.message });
      else if (err instanceof ApiError && err.code === 'weak_password') setErrors({ password: err.message });
      else if (err instanceof ApiError && err.code === 'validation_error') {
        const details = (err.details ?? {}) as Record<string, string[]>;
        setErrors(Object.fromEntries(Object.entries(details).map(([k, v]) => [k, v.join(' ')])));
      } else setErrors({ form: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthFrame title="Create a student account">
      <form onSubmit={onSubmit} className="flex flex-col gap-3" noValidate>
        <TextField
          label="Email"
          type="email"
          hint="You will sign in with this address."
          autoComplete="email"
          inputMode="email"
          value={form.email}
          onChange={set('email')}
          error={errors.email}
          required
        />
        <TextField label="Full name" autoComplete="name" value={form.display_name} onChange={set('display_name')} />
        <PasswordField
          label="Password"
          autoComplete="new-password"
          value={form.password}
          onChange={set('password')}
          error={errors.password}
          required
        />
        <PasswordField
          label="Confirm password"
          autoComplete="new-password"
          value={form.confirm}
          onChange={set('confirm')}
          error={errors.confirm}
          required
        />
        {errors.form && (
          <p className="field-error" role="alert">
            {errors.form}
          </p>
        )}
        <button type="submit" className="btn btn-primary mt-1" disabled={busy}>
          {busy ? 'Creating account…' : 'Create account'}
        </button>
      </form>
      <p className="mt-4 text-sm text-soft">
        Already registered? <Link to="/login">Sign in</Link>
      </p>
    </AuthFrame>
  );
}
