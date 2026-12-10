/** /admin/presets/new and /admin/presets/:presetKey — visual grading preset editor. */
import { Link, useParams, useSearchParams } from 'react-router';
import { AdminPage } from '@/app/layouts';
import { ErrorNotice, Loading, PageHeader } from '@/components/ui';
import { errorMessage } from '@/lib/api';
import { useResource } from '@/lib/useResource';
import { gradingApi } from '../client';
import { EditorForm, type Seed } from './EditorForm';

export function PresetEditorPage() {
  const { presetKey } = useParams();
  const [search] = useSearchParams();
  const from = search.get('from'); // "key@version" when cloning

  const strategies = useResource(() => gradingApi.strategies(), []);
  const preset = useResource(() => (presetKey ? gradingApi.preset(presetKey) : Promise.resolve(null)), [presetKey]);
  const source = useResource(() => (from && !presetKey ? gradingApi.preset(from.split('@')[0]) : Promise.resolve(null)), [from, presetKey]);

  const loading = strategies.loading || preset.loading || source.loading;
  const error = strategies.error ?? preset.error ?? source.error;
  const back = <Link to="/admin/presets">Grading presets</Link>;

  if (error) {
    return (
      <AdminPage wide>
        <PageHeader title="Grading preset" back={back} />
        <ErrorNotice message={error} onRetry={() => { void strategies.reload(); void preset.reload(); }} />
      </AdminPage>
    );
  }
  if (loading || !strategies.data) {
    return (
      <AdminPage wide>
        <PageHeader title="Grading preset" back={back} />
        <Loading />
      </AdminPage>
    );
  }

  let seed: Seed | null = null;
  if (source.data && from) {
    const version = source.data.versions.find((v) => `${v.ref}` === from) ?? source.data.versions[source.data.versions.length - 1];
    seed = { strategy: version.strategy, params: version.params, name: `${source.data.name} (copy)`, from: version.ref };
  }
  if (from && !presetKey && !source.data) {
    return (
      <AdminPage wide>
        <PageHeader title="Grading preset" back={back} />
        <ErrorNotice message={errorMessage('The preset to copy could not be loaded.')} />
      </AdminPage>
    );
  }
  return <EditorForm key={presetKey ?? `new-${from ?? ''}`} strategies={strategies.data} preset={preset.data} seed={seed} back={back} />;
}
