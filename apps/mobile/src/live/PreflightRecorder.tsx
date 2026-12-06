// SPDX-License-Identifier: AGPL-3.0-or-later
import { CameraView, useCameraPermissions } from 'expo-camera';
import { useEffect, useRef, useState } from 'react';
import { Modal, Platform, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import type { LiveMessages } from '@/i18n/messages';
import { useTheme } from '@/theme/useTheme';
import { StudioButton } from '@/ui';
import {
  type Clip,
  MAX_SECONDS,
  RECORD_MAX_BYTES,
  recordedDuration,
  secondsLeft,
  VIDEO_BITRATE,
  VIDEO_QUALITY,
} from './preflight-video';

/**
 * The recorder of the site video (#370): the app's own `CameraView` in video mode.
 *
 * ## Why the camera of the app and not the system's (`ImagePicker.launchCameraAsync`)
 *
 * Both were weighed; this one won on four counts the system camera cannot give:
 *
 * - **Muted** (`mute`): no sound is recorded, so no microphone permission is asked
 *   for a video about the SITE, and no audio ever reaches the model that reads it.
 *   iOS's `UIImagePickerController` records sound and asks for the microphone.
 * - **720p at 6 Mb/s on both platforms** (`videoQuality`, `videoBitrate`): ~22 MB
 *   for the 30 s, half the API's cap. The picker's `videoQuality` is iOS only.
 * - **OUR countdown and OUR stop**, in the pilot's language, with the 30 s and the
 *   API's weight enforced by the recorder itself (`maxDuration`, `maxFileSize`).
 * - **It is the camera already in the binary** (`expo-camera`, the QR of the link
 *   screen): nothing native is added for it, so it works on today's dev client.
 *
 * The library stays as the second way in (`PreflightVideoCard`), for a clip filmed
 * before opening the app or on a phone whose camera this screen cannot open.
 *
 * Nothing 3D, and nothing but the camera on screen while it records: the modal
 * covers the command post on purpose — the pilot is turning on the spot.
 */
export function PreflightRecorder({
  visible,
  words,
  onDone,
  onClose,
  onError,
}: {
  visible: boolean;
  words: LiveMessages['preflightVideo'];
  onDone(clip: Clip): void;
  onClose(): void;
  onError(message: string): void;
}) {
  const { colors, space, type, radius } = useTheme();
  const [permission, requestPermission] = useCameraPermissions();
  const camera = useRef<CameraView | null>(null);
  const [ready, setReady] = useState(false);
  const [recording, setRecording] = useState(false);
  const [startedAt, setStartedAt] = useState<number | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const cancelled = useRef(false);
  const asked = useRef(false);
  // The parent's callbacks, read at call time: an inline arrow from the screen must
  // not re-run the permission effect on every render.
  const outward = useRef({ onError, onClose, denied: words.cameraDenied });
  outward.current = { onError, onClose, denied: words.cameraDenied };

  // The permission is asked the moment the recorder opens, never before, and once.
  useEffect(() => {
    if (!visible) {
      asked.current = false;
      setReady(false);
      setRecording(false);
      setStartedAt(null);
      return;
    }
    if (!permission || permission.granted || asked.current) return;
    asked.current = true;
    const refuse = () => {
      outward.current.onError(outward.current.denied);
      outward.current.onClose();
    };
    if (!permission.canAskAgain) {
      refuse();
      return;
    }
    void requestPermission()
      .then((answer) => {
        if (!answer.granted) refuse();
      })
      .catch(refuse);
  }, [visible, permission, requestPermission]);

  // The countdown's clock: four ticks a second so «Quedan 12 s» never lags a whole one.
  useEffect(() => {
    if (!recording) return;
    const id = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(id);
  }, [recording]);

  const start = async () => {
    const view = camera.current;
    if (!view || recording) return;
    cancelled.current = false;
    const began = Date.now();
    setStartedAt(began);
    setNow(began);
    setRecording(true);
    try {
      const result = await view.recordAsync({
        maxDuration: MAX_SECONDS,
        maxFileSize: RECORD_MAX_BYTES,
        // iOS honours `videoBitrate` only with an explicit codec; H.264 is what
        // every reader on the other side takes.
        ...(Platform.OS === 'ios' ? { codec: 'avc1' as const } : {}),
      });
      const elapsed = Date.now() - began;
      setRecording(false);
      if (cancelled.current) return;
      if (!result?.uri) {
        onError(words.recordFailed);
        onClose();
        return;
      }
      onDone({ uri: result.uri, mimeType: null, durationMs: recordedDuration(elapsed) });
    } catch {
      setRecording(false);
      if (!cancelled.current) {
        onError(words.recordFailed);
        onClose();
      }
    }
  };

  const stop = () => {
    camera.current?.stopRecording();
  };

  const cancel = () => {
    if (recording) {
      cancelled.current = true;
      camera.current?.stopRecording();
    }
    onClose();
  };

  const left = startedAt === null ? MAX_SECONDS : secondsLeft(now - startedAt);
  const progress = startedAt === null ? 0 : Math.min(1, (now - startedAt) / (MAX_SECONDS * 1000));

  return (
    <Modal
      visible={visible}
      animationType="slide"
      presentationStyle="fullScreen"
      // Every orientation: a tablet held landscape must not be turned by a modal.
      supportedOrientations={['portrait', 'portrait-upside-down', 'landscape']}
      onRequestClose={cancel}
    >
      <SafeAreaView
        edges={['top', 'left', 'right', 'bottom']}
        style={{ flex: 1, backgroundColor: colors.background, padding: space.lg, gap: space.md }}
      >
        <Text style={[type.meta, { color: colors.mutedForeground }]}>
          {`// ${words.recorderTitle}`}
        </Text>
        <Text style={[type.caption, { color: colors.foreground }]}>{words.recorderHint}</Text>
        <View
          style={{
            flex: 1,
            borderRadius: radius.lg,
            overflow: 'hidden',
            backgroundColor: colors.muted,
          }}
        >
          {visible && permission?.granted ? (
            <CameraView
              ref={camera}
              style={StyleSheet.absoluteFill}
              mode="video"
              mute
              videoQuality={VIDEO_QUALITY}
              videoBitrate={VIDEO_BITRATE}
              onCameraReady={() => setReady(true)}
              onMountError={() => {
                onError(words.noCamera);
                onClose();
              }}
            />
          ) : null}
          {!ready ? (
            <View
              style={[StyleSheet.absoluteFill, { alignItems: 'center', justifyContent: 'center' }]}
            >
              <Text style={[type.caption, { color: colors.mutedForeground }]}>
                {words.cameraStarting}
              </Text>
            </View>
          ) : null}
        </View>
        <View style={{ gap: space.xs }}>
          <Text
            testID="preflight-countdown"
            accessibilityLiveRegion="polite"
            style={[type.mono, { color: colors.foreground, textAlign: 'center' }]}
          >
            {words.secondsLeft.replace('{s}', String(left))}
          </Text>
          <View
            style={{
              height: 4,
              borderRadius: 2,
              backgroundColor: colors.muted,
              overflow: 'hidden',
            }}
          >
            <View
              style={{
                height: 4,
                width: `${Math.round(progress * 100)}%`,
                backgroundColor: colors.foreground,
              }}
            />
          </View>
        </View>
        {recording ? (
          <StudioButton label={words.recordStop} variant="danger" onPress={stop} />
        ) : (
          <StudioButton label={words.recordStart} disabled={!ready} onPress={() => void start()} />
        )}
        <StudioButton label={words.recordCancel} variant="quiet" onPress={cancel} />
      </SafeAreaView>
    </Modal>
  );
}
