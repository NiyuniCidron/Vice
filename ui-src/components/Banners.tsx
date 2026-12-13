import {useState} from 'react';
import {useStore, type BannerId} from '../state/store';
import {AV1_SUPPORTED, H264_SUPPORTED} from '../lib/env';
import {IconClose, IconWarning} from './Icons';
import {Modal} from './Modal';
import {OverlayPortal} from './OverlayPortal';
import {CommandBlock, useCommandCopy} from './CommandCopy';
import {t} from '../lib/i18n';
import {needsGsrSetup} from './GsrSetup';

const GSR_FLATPAK_INSTALL = 'flatpak install flathub com.dec05eba.gpu_screen_recorder';

/**
 * The states worth interrupting for. Wording is carried over from the
 * releases that introduced each one: it took real back and forth with the
 * reporters to land on text that says what happened and what to do about it.
 */
export function Banners() {
  const {state, dispatch} = useStore();
  const {status, dismissed} = state;

  const showing = (id: BannerId) => !dismissed.includes(id);
  const dismiss = (banner: BannerId) => () => dispatch({type: 'dismiss', banner});

  // The Flatpak's setup step already says this, louder and with the fix.
  const recorderDown =
    status.ready === false && Boolean(status.recorder_error) && !needsGsrSetup(status, state.gsrInstall);
  const media = status.media_tools;
  const [fixOpen, setFixOpen] = useState(false);
  const ffmpegMissing = Boolean(media && (!media.ffmpeg || !media.ffprobe));

  return (
    <div className="banners">
      {/* Not dismissible: the daemon is up but nothing is being recorded, so
          the window exists mainly to say this and keep Settings reachable. */}
      {recorderDown ? (
        <Banner tone="error">
          <strong>{t('banners.notRecording')}</strong>
          <span className="banner-mono">{status.recorder_error}</span>
          <span>{t('banners.notRecordingHelp')}</span>
        </Banner>
      ) : null}

      {/* Not dismissible either: without ffprobe no clip can be saved. */}
      {ffmpegMissing ? (
        <Banner tone="error">
          <strong>{t('banners.ffmpegMissing')}</strong>
          <span>{t('banners.ffmpegMissingHelp')}</span>
        </Banner>
      ) : null}

      {media && !ffmpegMissing && (media.h264 === null || media.limited) && showing('h264-encoder') ? (
        <Banner
          tone="warning"
          onDismiss={dismiss('h264-encoder')}
          action={
            media.fix.length ? (
              <button type="button" className="btn btn-quiet btn-sm" onClick={() => setFixOpen(true)}>
                {t('banners.showFix')}
              </button>
            ) : undefined
          }>
          <strong>{media.h264 === null ? t('banners.noH264') : t('banners.h264Limited')}</strong>
          {media.fix.length ? null : (
            <span>{media.h264 === null ? t('banners.noH264Help') : t('banners.h264LimitedHelp')}</span>
          )}
        </Banner>
      ) : null}
      {/* Outside the scrolling page, like Home's other dialogs. */}
      <OverlayPortal>
        <FixCommandsModal open={fixOpen} commands={media?.fix ?? []} onClose={() => setFixOpen(false)} />
      </OverlayPortal>

      {status.cpu_fallback && showing('cpu') ? (
        <Banner tone="warning" onDismiss={dismiss('cpu')}>
          <strong>{t('banners.cpuFallback')}</strong>
          <span>
            {status.cpu_fallback_reason?.kind === 'nvenc_api'
              ? `${t('banners.cpuFallbackNvencApi', {
                  driver: status.cpu_fallback_reason.driver,
                  required: status.cpu_fallback_reason.required,
                })} ${
                  status.cpu_fallback_reason.source === 'flatpak'
                    ? ''
                    : status.cpu_fallback_reason.flatpak
                      ? t('banners.nvencUseFlatpak')
                      : t('banners.nvencGetFlatpak', {command: GSR_FLATPAK_INSTALL})
                }`
              : t('banners.cpuFallbackHelp')}
          </span>
        </Banner>
      ) : null}

      {status.codec_fallback && showing('codec-gpu') ? (
        <Banner tone="warning" onDismiss={dismiss('codec-gpu')}>
          <strong>{t('banners.codecFallback')}</strong>
          <span>{t('banners.codecFallbackHelp')}</span>
        </Banner>
      ) : null}

      {/* Without H.264, Vice plays clips through AV1 previews; this is for
          engines that decode neither. */}
      {!H264_SUPPORTED && !AV1_SUPPORTED && showing('codec-h264') ? (
        <Banner tone="warning" onDismiss={dismiss('codec-h264')}>
          <strong>{t('banners.cannotPlay')}</strong>
          <span>{t('banners.cannotPlayHelp')}</span>
          <span className="banner-mono">sudo apt install python3-pyqt6.qtwebengine</span>
          <span className="banner-mono">sudo dnf install python3-pyqt6-webengine</span>
          <span className="banner-mono">sudo zypper install python3-qt6-webengine</span>
        </Banner>
      ) : null}
    </div>
  );
}

/**
 * The RPM Fusion commands, shown and copied the same way as the update
 * notice's command.
 */
function FixCommandsModal({open, commands, onClose}: {open: boolean; commands: string[]; onClose: () => void}) {
  const [copy, manualCopy] = useCommandCopy({
    copied: t('banners.commandsCopied'),
    manualTitle: t('banners.copyTitle'),
    manualBody: t('banners.copyByHand'),
  });
  return (
    <>
      <Modal
        open={open}
        title={t('banners.fixTitle')}
        onClose={onClose}
        footer={
          <>
            <button type="button" className="btn btn-quiet" onClick={onClose}>
              {t('common.close')}
            </button>
            <button type="button" className="btn" onClick={() => void copy(commands.join('\n'))}>
              {t('banners.copyCommands')}
            </button>
          </>
        }>
        <p>{t('banners.h264Fix')}</p>
        {commands.map(command => (
          <CommandBlock key={command} command={command} />
        ))}
      </Modal>
      {manualCopy}
    </>
  );
}

function Banner({
  tone,
  onDismiss,
  action,
  children,
}: {
  tone: 'error' | 'warning';
  onDismiss?: () => void;
  action?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <div className="banner" data-tone={tone} role={tone === 'error' ? 'alert' : 'status'}>
      <IconWarning size={17} className="banner-icon" />
      <div className="banner-text">{children}</div>
      {action ? <div className="banner-action">{action}</div> : null}
      {onDismiss ? (
        <button type="button" className="banner-close" onClick={onDismiss} aria-label={t('common.dismiss')}>
          <IconClose size={14} />
        </button>
      ) : null}
    </div>
  );
}
