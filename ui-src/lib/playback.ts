import {useEffect, useState, type RefObject} from 'react';

import {AV1_SUPPORTED, H264_SUPPORTED, HEVC_SUPPORTED, nativeLog} from './env';
import type {Clip} from './types';
import {t} from './i18n';

/**
 * The codec the daemon should make previews in: H.264 where this engine
 * decodes it, AV1 where only that works (stock Fedora), or null when neither
 * does and no preview would help.
 */
export function proxyCodec(): 'h264' | 'av1' | null {
  if (H264_SUPPORTED) return 'h264';
  if (AV1_SUPPORTED) return 'av1';
  return null;
}

/**
 * True when this engine cannot decode a clip's codec and a preview in one it
 * can is available, so playback has to go through the daemon's proxy.
 */
export function clipNeedsProxy(clip: Clip | null | undefined): boolean {
  const codec = (clip?.vcodec ?? '').toLowerCase();
  const playable =
    codec === 'h264' || codec === 'avc1'
      ? H264_SUPPORTED
      : codec === 'hevc' || codec === 'h265'
        ? HEVC_SUPPORTED
        : true;
  return !playable && proxyCodec() !== null;
}

/**
 * What to feed a video element for a clip: the file itself, or the proxy when
 * the codec cannot play in this window. `video_url` already carries a content
 * revision, so it doubles as a cache key.
 */
export function playbackUrl(clip: Clip | null | undefined): string {
  if (!clip?.video_url) return '';
  if (!clipNeedsProxy(clip)) return clip.video_url;
  // proxy=1 is the H.264 preview, proxy=av1 the AV1 one.
  return `${clip.video_url}&${proxyCodec() === 'av1' ? 'proxy=av1' : 'proxy=1'}`;
}

/** Frame-accurate enough for a scrub, and cheap on engines that offer it. */
export function seekTo(video: HTMLVideoElement | null, seconds: number): void {
  if (!video) return;
  const target = Math.max(0, Number(seconds) || 0);
  try {
    if (typeof video.fastSeek === 'function') video.fastSeek(target);
    else video.currentTime = target;
  } catch {
    video.currentTime = target;
  }
}

/** Play without treating an interrupted promise as an error worth reporting. */
export function playQuietly(video: HTMLVideoElement | null): void {
  void video?.play().catch(() => {});
}

/** hh:mm:ss.mmm, the timecode format the trim readout uses. */
export function timecode(seconds: number): string {
  const s = Math.max(0, Number(seconds) || 0);
  const pad = (n: number) => String(Math.floor(n)).padStart(2, '0');
  const ms = String(Math.round((s % 1) * 1000)).padStart(3, '0');
  return `${pad(s / 3600)}:${pad((s % 3600) / 60)}:${pad(s % 60)}.${ms}`;
}

/** Map a MediaError to something a log reader can act on. */
function mediaErrorName(err: MediaError | null): string {
  const names: Record<number, string> = {
    1: 'ABORTED',
    2: 'NETWORK',
    3: 'DECODE',
    4: 'SRC_NOT_SUPPORTED',
  };
  return err ? names[err.code] ?? `code ${err.code}` : 'unknown';
}

export function videoFailureMessage(): string {
  return H264_SUPPORTED || AV1_SUPPORTED
    ? t('viewer.playbackFailed')
    : t('viewer.noH264Decoder');
}

/**
 * Watch a video element for the two shapes playback failure takes.
 *
 * A broken file fires `error`. A WebEngine build missing the codec does not:
 * the audio track plays normally and the video track is dropped in silence,
 * leaving videoWidth at 0. Every Vice clip has a video track, so a zero width
 * after load is a failure (#79). Clearing src on close also fires `error`,
 * which is not one.
 */
export function useVideoFailure(
  ref: RefObject<HTMLVideoElement | null>,
  // Whether the element is on screen. Both owners render nothing while they
  // are closed, so the element does not exist yet on their first render, and
  // subscribing only then meant the failure overlay could never appear.
  present: boolean,
): boolean {
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const video = ref.current;
    if (!video) return;
    const hasSource = () => Boolean(video.getAttribute('src'));
    // Which of the two shapes it took, and on what, is the only thing that
    // makes a playback report diagnosable from the reporter's machine.
    const report = (why: string) =>
      nativeLog(
        `video failed: ${why} h264=${H264_SUPPORTED} hevc=${HEVC_SUPPORTED} av1=${AV1_SUPPORTED} ` +
          `src=${(video.currentSrc || '').slice(-80)}`,
      );
    const onError = () => {
      if (!hasSource()) return;
      report(mediaErrorName(video.error));
      setFailed(true);
    };
    const onLoadedData = () => {
      if (!hasSource()) return;
      if (video.videoWidth === 0) report('NO_VIDEO_TRACK');
      setFailed(video.videoWidth === 0);
    };
    const onLoadStart = () => hasSource() && setFailed(false);
    video.addEventListener('error', onError);
    video.addEventListener('loadeddata', onLoadedData);
    video.addEventListener('loadstart', onLoadStart);
    return () => {
      video.removeEventListener('error', onError);
      video.removeEventListener('loadeddata', onLoadedData);
      video.removeEventListener('loadstart', onLoadStart);
    };
  }, [ref, present]);

  return failed;
}
