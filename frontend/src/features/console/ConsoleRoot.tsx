import { useEffect } from 'react';
import { Link, useParams } from 'react-router';
import { Loading, ErrorNotice } from '@/components/ui';
import type { ConsoleApi } from './api/consoleApi';
import { Banner } from './components/Banner';
import { Calculator } from './components/Calculator';
import { FinishSectionDialog, IntegrityDialog, InstructionsDialog, SessionDialog, SubmitDialogs, TimeUpDialog } from './components/Dialogs';
import { Footer } from './components/Footer';
import { Header } from './components/Header';
import { Palette } from './components/Palette';
import { AnnouncementBar, AnnouncementsDialog, ChoiceConfirmDialog, ChoiceScreen, CloseNoticeDialog, PauseOverlay } from './components/V2Panels';
import { QuestionPane } from './components/QuestionPane';
import { SectionBar } from './components/SectionBar';
import { WaitingScreen } from './components/WaitingScreen';
import { useConsole } from './hooks/useConsole';
import './console.css';

/** The single console used for live attempts and admin preview. */
export function ConsoleRoot({ api }: { api: ConsoleApi }) {
  const c = useConsole(api);
  const params = useParams();

  useEffect(() => {
    document.title = c.state ? `${c.state.exam.title} — Paperline` : 'Examination — Paperline';
  }, [c.state]);

  if (c.loadError) {
    return (
      <div className="cbt-center">
        <div className="cbt-card">
          <h1>The exam could not be opened</h1>
          <ErrorNotice message={c.loadError} onRetry={() => window.location.reload()} />
        </div>
      </div>
    );
  }
  if (!c.state || !c.paper) {
    return (
      <div className="cbt-center">
        <Loading label="Opening your exam…" />
      </div>
    );
  }

  if (c.previewDone) {
    return (
      <div className="cbt-center">
        <div className="cbt-card">
          <h1>Preview complete</h1>
          <p>This was a simulated submission. Nothing was saved or graded.</p>
          <Link className="cbt-dlg-btn is-primary" to={`/admin/exams/${params.examId}/summary`} style={{ display: 'inline-block', lineHeight: '34px', textDecoration: 'none' }}>
            Exit preview
          </Link>
        </div>
      </div>
    );
  }

  const calc = c.policies?.calculator ?? 'none';
  const showContent = !c.waiting && c.currentQuestion;
  // Optional sections: the selection screen replaces the question area until the choice is made
  // (it can be postponed only while other sections are open).
  const showChoice = c.choicePending && (c.choiceOpen || !showContent);

  return (
    <>
      {api.preview && (
        <div className="cbt-previewbar" role="note">
          <span>Admin preview — nothing is saved</span>
          <Link to={`/admin/exams/${params.examId}/summary`}>Exit preview</Link>
        </div>
      )}
      <div className={`cbt-root ${api.preview ? 'is-preview' : ''}`}>
        <Header c={c} />
        <SectionBar c={c} />
        {showChoice ? (
          <main className="cbt-main" style={{ gridColumn: '1 / -1' }} aria-label="Choose sections">
            <Banner banner={c.banner} onDismiss={c.dismissBanner} />
            <AnnouncementBar c={c} />
            <ChoiceScreen c={c} canDefer={!!showContent} />
          </main>
        ) : showContent ? (
          <>
            <main className="cbt-main" aria-label="Question">
              <Banner banner={c.banner} onDismiss={c.dismissBanner} />
              <AnnouncementBar c={c} />
              <QuestionPane c={c} />
            </main>
            <Palette c={c} />
            {c.paletteOpen && <div className="cbt-scrim" onClick={() => c.setPaletteOpen(false)} aria-hidden="true" />}
          </>
        ) : (
          <main className="cbt-main" style={{ gridColumn: '1 / -1' }}>
            <Banner banner={c.banner} onDismiss={c.dismissBanner} />
            <AnnouncementBar c={c} />
            {c.waiting ? <WaitingScreen c={c} /> : <p style={{ padding: 20 }}>No questions are available.</p>}
          </main>
        )}
        <Footer c={c} />
      </div>

      {c.calculatorOpen && calc !== 'none' && <Calculator variant={calc} onClose={c.closeCalculator} />}
      <InstructionsDialog c={c} />
      <SubmitDialogs c={c} />
      <FinishSectionDialog c={c} />
      <TimeUpDialog c={c} />
      <SessionDialog c={c} />
      <IntegrityDialog c={c} />
      <ChoiceConfirmDialog c={c} />
      <AnnouncementsDialog c={c} />
      <CloseNoticeDialog c={c} />
      <PauseOverlay c={c} />
    </>
  );
}
