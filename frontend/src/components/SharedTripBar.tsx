import { useState } from 'react';
import TravellerBadge from './TravellerBadge';

export interface Share {
  tripId: string;
  key: string;
  role: 'edit' | 'view';
  viewKey: string | null;
  version: number;
}

/** Someone else's saved edit, or one of yours that gave way to theirs. */
export interface SyncNotice {
  id: number;
  author: string | null;
  text: string;
  kind: 'theirs' | 'conflict';
}

interface Props {
  share: Share | null;
  author: string;
  status: 'idle' | 'saving' | 'saved' | 'error';
  notices: SyncNotice[];
  isBusy: boolean;
  onAuthor: (name: string) => void;
  onShare: () => void;
  onDismiss: () => void;
}

function linkFor(tripId: string, key: string): string {
  const url = new URL(window.location.href);
  url.search = '';
  url.searchParams.set('trip', tripId);
  url.searchParams.set('key', key);
  return url.toString();
}

/**
 * Sharing a trip: one link to edit it together, one to look. Whoever has the
 * trip open sees the others' edits as they save them, with who made them.
 */
export default function SharedTripBar({ share, author, status, notices, isBusy, onAuthor, onShare, onDismiss }: Props) {
  const [copied, setCopied] = useState<'edit' | 'view' | null>(null);
  const [name, setName] = useState(author);

  async function copy(which: 'edit' | 'view', key: string) {
    const link = linkFor(share?.tripId ?? '', key);
    try {
      await navigator.clipboard.writeText(link);
    } catch {
      window.prompt('Copy this link', link);
    }
    setCopied(which);
    window.setTimeout(() => setCopied(null), 1800);
  }

  const nameField = (
    <label className="share-name">
      <span>Your name</span>
      <input
        value={name}
        maxLength={40}
        placeholder="so others see who changed what"
        onChange={(event) => setName(event.target.value)}
        onBlur={() => name.trim() && onAuthor(name.trim())}
        onKeyDown={(event) => {
          if (event.key === 'Enter' && name.trim()) onAuthor(name.trim());
        }}
      />
    </label>
  );

  if (!share) {
    return (
      <section className="share" aria-label="Share this trip">
        <div className="share-row">
          {nameField}
          <button
            type="button"
            className="btn-small"
            disabled={isBusy || !name.trim()}
            onClick={() => {
              onAuthor(name.trim());
              onShare();
            }}
          >
            Share this trip
          </button>
        </div>
        <p className="share-hint">Anyone with the link plans it with you; their changes show up here as they make them.</p>
      </section>
    );
  }

  return (
    <section className="share is-shared" aria-label="Shared trip">
      <div className="share-row">
        <span className="share-state">
          {share.role === 'edit' ? 'Shared trip' : 'View only'}
          {share.role === 'edit' && (
            <span className={`share-status is-${status}`}>
              {status === 'saving' ? 'Saving…' : status === 'error' ? 'Not saved, retrying' : `Saved, version ${share.version}`}
            </span>
          )}
        </span>
        {share.role === 'edit' && (
          <span className="share-links">
            <button type="button" className="btn-small" onClick={() => void copy('edit', share.key)}>
              {copied === 'edit' ? 'Copied' : 'Copy edit link'}
            </button>
            {share.viewKey && (
              <button type="button" className="btn-small" onClick={() => void copy('view', share.viewKey ?? '')}>
                {copied === 'view' ? 'Copied' : 'Copy view link'}
              </button>
            )}
          </span>
        )}
      </div>
      {share.role === 'edit' ? (
        !author && nameField
      ) : (
        <p className="share-hint">You can look around; changes you make here aren't saved to the shared trip.</p>
      )}

      {notices.length > 0 && (
        <div className="share-notices" role="status">
          <ul>
            {notices.map((notice) => (
              <li key={notice.id} className={notice.kind === 'conflict' ? 'is-conflict' : ''}>
                {notice.author && <TravellerBadge name={notice.author} />}
                <span>
                  {notice.author && <strong>{notice.author}</strong>} {notice.text}
                </span>
              </li>
            ))}
          </ul>
          <button type="button" className="link" onClick={onDismiss}>
            Got it
          </button>
        </div>
      )}
    </section>
  );
}
