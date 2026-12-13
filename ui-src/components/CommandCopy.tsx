import {useState, type ReactElement} from 'react';

import {copyToClipboard} from '../lib/clipboard';
import {useStore} from '../state/store';
import {Modal} from './Modal';

/**
 * Copying a terminal command the way the update notice does: a toast when it
 * worked, and a dialog with the text to copy by hand when the clipboard was
 * not available. Returns the copy function and that dialog, which the caller
 * renders.
 */
export function useCommandCopy({
  copied,
  manualTitle,
  manualBody,
}: {
  copied: string;
  manualTitle: string;
  manualBody: string;
}): [(text: string) => Promise<void>, ReactElement] {
  const {notify} = useStore();
  const [manualCopy, setManualCopy] = useState<string | null>(null);

  const copy = async (text: string) => {
    if (!text) return;
    if (await copyToClipboard(text)) {
      notify({kind: 'info', title: copied, tone: 'accent', holdMs: 4000});
    } else {
      setManualCopy(text);
    }
  };

  const manual = (
    <Modal open={manualCopy !== null} title={manualTitle} onClose={() => setManualCopy(null)}>
      <p>{manualBody}</p>
      <textarea
        className="manual-copy"
        readOnly
        value={manualCopy ?? ''}
        rows={Math.max(2, (manualCopy ?? '').split('\n').length + 1)}
      />
    </Modal>
  );

  return [copy, manual];
}

/** A command shown the way the update notice shows its own, selectable. */
export function CommandBlock({command}: {command: string}) {
  return <code className="update-cmd mono">{command}</code>;
}
