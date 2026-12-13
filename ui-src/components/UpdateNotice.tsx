import {useEffect, useState} from 'react';

import {api} from '../lib/api';
import {openExternal} from '../lib/env';
import {useStore} from '../state/store';
import {CommandBlock, useCommandCopy} from './CommandCopy';
import {Modal} from './Modal';
import {t} from '../lib/i18n';

const DISMISSED_KEY = 'vice_update_dismissed';

/**
 * The "a new version is out" notice.
 *
 * It appears once per release. "Later" retires that version for good, stored
 * on the daemon as well as locally because the native window's localStorage
 * does not survive a restart on every QtWebEngine build. The chip in the
 * sidebar stays either way, so the update is still findable.
 */
export function UpdateNotice({
  forceOpen,
  onClose,
}: {
  forceOpen: boolean;
  onClose: () => void;
}) {
  const {state} = useStore();
  const update = state.update;
  const [auto, setAuto] = useState(false);
  const [copyCommand, manualCopy] = useCommandCopy({
    copied: t('update.commandCopied'),
    manualTitle: t('update.copyTitle'),
    manualBody: t('update.copyByHand'),
  });

  useEffect(() => {
    if (!update?.version) return;
    let cancelled = false;
    if (localStorage.getItem(DISMISSED_KEY) === update.version) return;
    void api
      .getAppState()
      .then(s => {
        if (cancelled) return;
        if (s.update_dismissed_version === update.version) {
          localStorage.setItem(DISMISSED_KEY, update.version);
          return;
        }
        setAuto(true);
      })
      .catch(() => !cancelled && setAuto(true));
    return () => {
      cancelled = true;
    };
  }, [update?.version]);

  if (!update?.version) return null;

  const command = update.install?.command ?? '';
  const open = auto || forceOpen;

  const close = () => {
    setAuto(false);
    onClose();
  };

  const dismiss = () => {
    localStorage.setItem(DISMISSED_KEY, update.version);
    void api.setAppState({update_dismissed_version: update.version}).catch(err => {
      console.debug('Recording the dismissed update failed', err);
    });
    close();
  };

  return (
    <>
      <Modal
        open={open}
        title={t('update.title', {version: update.version})}
        onClose={close}
        footer={
          <>
            <button type="button" className="btn btn-quiet" onClick={dismiss}>
              {t('update.later')}
            </button>
            <button
              type="button"
              className="btn btn-quiet"
              onClick={() => openExternal(update.url)}>
              {t('update.releaseNotes')}
            </button>
            {command ? (
              <button type="button" className="btn" onClick={() => void copyCommand(command)}>
                {t('update.copyCommand')}
              </button>
            ) : null}
          </>
        }>
        <p>
          {t('update.youAreOn', {version: state.status.version || t('update.olderRelease')})}
          {command ? t('update.updateWith') : ''}
        </p>
        {command ? <CommandBlock command={command} /> : null}
        {update.notes?.length ? (
          <ul className="update-notes">
            {update.notes.map(note => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        ) : null}
      </Modal>

      {manualCopy}
    </>
  );
}
