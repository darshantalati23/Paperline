/** /admin/imports — upload, recent jobs, format reference and prompt generator. */
import { AdminPage } from '@/app/layouts';
import { PageHeader } from '@/components/ui';
import { JobsTable } from './JobsTable';
import { PromptPanel } from './PromptPanel';
import { ReferencePanel } from './ReferencePanel';
import { UploadPanel } from './UploadPanel';

export function ImportsPage() {
  return (
    <AdminPage wide>
      <PageHeader
        title="Import examinations"
        description="Bring questions in from a ZIP archive. Imports create or extend draft examinations only; nothing is ever published by an import."
      />
      <div className="ops-imports">
        <div className="ops-stack">
          <UploadPanel />
          <JobsTable />
        </div>
        <div className="ops-stack">
          <ReferencePanel />
          <PromptPanel />
        </div>
      </div>
    </AdminPage>
  );
}
