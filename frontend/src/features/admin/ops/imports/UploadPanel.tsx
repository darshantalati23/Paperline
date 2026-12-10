import { useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import { errorMessage } from '@/lib/api';
import { importApi } from '../client';
import { formatBytes } from '../shared/bits';

const LIMIT_NOTE = 'Archives larger than the server limit (25 MB by default) are rejected.';

/** Drag-and-drop or file-picker upload. A usable archive always becomes a job, even if it is invalid. */
export function UploadPanel() {
  const navigate = useNavigate();
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const send = async (file: File | undefined) => {
    if (!file) return;
    setError(null);
    if (!/\.zip$/i.test(file.name)) {
      setError('Choose a .zip file exported in the Paperline format.');
      return;
    }
    setBusy(true);
    try {
      const job = await importApi.upload(file);
      navigate(`/admin/imports/${job.id}`);
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby="upload-title" className="ops-block">
      <h2 id="upload-title" className="text-lg">Upload an archive</h2>
      <div
        className={`ops-drop ${over ? 'is-over' : ''}`}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); void send(e.dataTransfer.files[0]); }}
      >
        <p>Drop a ZIP file here, or</p>
        <button type="button" className="btn btn-primary" disabled={busy} onClick={() => input.current?.click()}>
          {busy ? 'Uploading and checking…' : 'Choose a ZIP file'}
        </button>
        <input
          ref={input}
          type="file"
          accept=".zip,application/zip"
          className="sr-only"
          aria-label="ZIP archive"
          tabIndex={-1}
          onChange={(e) => { void send(e.target.files?.[0]); e.target.value = ''; }}
        />
        <p className="ops-hint">{LIMIT_NOTE} Uploading only stages and checks the file; nothing is created until you commit.</p>
      </div>
      {error && <div className="notice notice-danger mt-2" role="alert">{error}</div>}
    </section>
  );
}

export { formatBytes };
