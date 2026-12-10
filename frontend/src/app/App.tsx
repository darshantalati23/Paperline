/**
 * Route map. Each feature module exports its pages from an index file so
 * that features can be developed independently.
 *
 *   /login, /register                         auth
 *   /exams, /exams/:examId                    student catalogue + pre-start
 *   /attempt/:attemptId                       live console (no app navigation)
 *   /attempt/:attemptId/receipt               submission receipt
 *   /results, /results/:attemptId[/review|/:tab]  released results (V2 tabs)
 *   /history, /learning[/practice[/:id]]      performance history, notebook, practice
 *   /admin/...                                authoring and operations studio
 */
import { BrowserRouter, Navigate, Route, Routes } from 'react-router';
import { Loading } from '@/components/ui';
import { AuthProvider, RequireRole, homePathFor, useAuth } from '@/features/auth/AuthContext';
import { LoginPage, RegisterPage } from '@/features/auth/AuthPages';
import * as Student from '@/features/student';
import * as Console from '@/features/console';
import * as Authoring from '@/features/admin/authoring';
import * as Ops from '@/features/admin/ops';
import * as Learning from '@/features/learning';
import { AdminLayout, StudentLayout } from './layouts';

function Home() {
  const { user, ready } = useAuth();
  if (!ready) return <Loading />;
  return <Navigate to={user ? homePathFor(user.role) : '/login'} replace />;
}

function NotFound() {
  return (
    <main className="app-main">
      <h1>Page not found</h1>
      <p className="mt-2 text-sm text-soft">
        The address may be mistyped, or the page may have moved. <a href="/">Go to your home page</a>.
      </p>
    </main>
  );
}

export function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<RegisterPage />} />

          {/* Student workspace */}
          <Route
            element={
              <RequireRole role="student">
                <StudentLayout />
              </RequireRole>
            }
          >
            <Route path="/exams" element={<Student.CataloguePage />} />
            <Route path="/exams/:examId" element={<Student.ExamIntroPage />} />
            <Route path="/attempt/:attemptId/receipt" element={<Student.ReceiptPage />} />
            <Route path="/results" element={<Student.ResultsListPage />} />
            <Route path="/results/:attemptId" element={<Student.ResultPage />} />
            <Route path="/results/:attemptId/review" element={<Student.ReviewPage />} />
            {/* V2 result views: overview | time | sections | compare | solutions */}
            <Route path="/results/:attemptId/:tab" element={<Student.ResultPage />} />
            <Route path="/history" element={<Student.HistoryPage />} />
            <Route path="/learning" element={<Learning.NotebookPage />} />
            <Route path="/learning/practice" element={<Learning.PracticeListPage />} />
            <Route path="/learning/practice/:sessionId" element={<Learning.PracticeSessionPage />} />
          </Route>

          {/* Live examination: full-screen console without application navigation */}
          <Route
            path="/attempt/:attemptId"
            element={
              <RequireRole role="student">
                <Console.AttemptConsolePage />
              </RequireRole>
            }
          />
          <Route
            path="/admin/exams/:examId/preview"
            element={
              <RequireRole role="admin">
                <Console.PreviewConsolePage />
              </RequireRole>
            }
          />

          {/* Administrator studio */}
          <Route
            path="/admin"
            element={
              <RequireRole role="admin">
                <AdminLayout />
              </RequireRole>
            }
          >
            <Route index element={<Authoring.ExamListPage />} />
            <Route path="exams/:examId" element={<Navigate to="build" replace />} />
            <Route path="exams/:examId/build" element={<Authoring.ExamBuilderPage />} />
            <Route path="exams/:examId/settings" element={<Authoring.ExamSettingsPage />} />
            <Route path="exams/:examId/summary" element={<Authoring.ExamSummaryPage />} />
            <Route path="exams/:examId/monitor" element={<Ops.MonitorPage />} />
            <Route path="exams/:examId/results" element={<Ops.ExamResultsPage />} />
            <Route path="exams/:examId/grading" element={<Ops.ExamGradingPage />} />
            <Route path="exams/:examId/analytics" element={<Ops.ExamAnalyticsPage />} />
            <Route path="questions" element={<Authoring.QuestionBankPage />} />
            <Route path="questions/new" element={<Authoring.QuestionEditPage />} />
            <Route path="questions/:questionId" element={<Authoring.QuestionEditPage />} />
            <Route path="presets" element={<Ops.PresetListPage />} />
            <Route path="presets/new" element={<Ops.PresetEditorPage />} />
            <Route path="presets/:presetKey" element={<Ops.PresetEditorPage />} />
            <Route path="imports" element={<Ops.ImportsPage />} />
            <Route path="imports/:jobId" element={<Ops.ImportJobPage />} />
          </Route>

          <Route path="*" element={<NotFound />} />
        </Routes>
      </AuthProvider>
    </BrowserRouter>
  );
}
