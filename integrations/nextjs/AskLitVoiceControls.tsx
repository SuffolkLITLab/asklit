'use client';
import {
  forwardRef,
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
} from 'react';
import { createVoiceController } from './asklitVoice';

export type MicrophoneTurn = {
  request: (path: string, body: {request_id: string}, credentials: {token: string}) => Promise<{answer: string; voice_question?: string; voice_audio?: string; sources: {filename: string; page: number; content: string}[]}>;
};
export type VoiceHandle = {
  reply: (text: string, audio?: string) => Promise<void>;
  streamPlayback: () => ((pcm: Uint8Array) => void) | null;
  isActive: () => boolean;
  fallback: (error: unknown) => boolean;
  stop: () => void;
  wait: () => void;
};
type Policy = { browser: boolean; paid: boolean; enabled?: boolean; voice_model?: string; live_input_rate?: number; listen_mode?: string; speak_mode?: string; persona?: string; voice_unavailable?: boolean };
type Props = {
  policy: Policy;
  answer: string;
  answerAudio?: string;
  busy: boolean;
  opening: string;
  getOpening: (signal: AbortSignal) => Promise<Blob>;
  getPolicy: () => Promise<Policy>;
  transcribe: (audio: Blob) => Promise<string>;
  synthesize: (text: string) => Promise<Blob>;
  onAudio: (recording: string) => Promise<void>;
  onLive: (turn: MicrophoneTurn) => Promise<void>;
  onTranscript: (text: string, auto: boolean) => Promise<void>;
  onError: (message: string) => void;
  onStage: (stage: string) => void;
};

const AskLitVoiceControls = forwardRef<VoiceHandle, Props>(
  function AskLitVoiceControls(props, ref) {
    const latest = useRef(props);
    latest.current = props;
    const controller = useRef<ReturnType<typeof createVoiceController> | null>(
      null
    );
    const [state, setState] = useState({ active: false, canFinish: false, browserFallback: false });
    const live = !!props.policy.voice_model;
    const mode = live ? 'voice-to-voice' : props.policy.listen_mode || 'browser';
    const [loop, setLoop] = useState(false);
    const [readReplies, setReadReplies] = useState(true);
    const [lang, setLang] = useState('');
    useEffect(() => {
      let mounted = true;
      const voice = createVoiceController({
        workletUrl: '/asklit-voice-worklet.js',
        getPolicy: () => latest.current.getPolicy(),
        getOpening: (signal: AbortSignal) => latest.current.getOpening(signal),
        transcribe: (audio: Blob) => latest.current.transcribe(audio),
        synthesize: (text: string) => latest.current.synthesize(text),
        onLive: (turn: MicrophoneTurn) => latest.current.onLive(turn),
        onAudio: (recording: string) => latest.current.onAudio(recording),
        onTranscript: (text: string, auto: boolean) =>
          latest.current.onTranscript(text, auto),
        onError: (message: string) => {
          if (mounted) latest.current.onError(message);
        },
        onState: (next: { active: boolean; stage: string; canFinish: boolean; browserFallback: boolean }) => {
          if (mounted) {
            setState(next);
            latest.current.onStage(next.stage);
          }
        },
      });
      controller.current = voice;
      const timer = setInterval(async () => {
        if (!voice.isActive()) return;
        try {
          const policy = await latest.current.getPolicy();
          if (mounted && (policy.voice_unavailable || policy.enabled === false ||
              policy.voice_model !== latest.current.policy.voice_model ||
              policy.listen_mode !== latest.current.policy.listen_mode || policy.speak_mode !== latest.current.policy.speak_mode)) {
            voice.stop();
            latest.current.onError('Voice settings changed. Reload the chat to continue.');
          }
        } catch (e) {
          if (mounted) {
            voice.stop();
            latest.current.onError(
              e instanceof Error ? e.message : 'Voice stopped.'
            );
          }
        }
      }, 15000);
      return () => {
        mounted = false;
        clearInterval(timer);
        voice.destroy();
        controller.current = null;
      };
    }, []);
    useEffect(() => {
      controller.current?.stop();
    }, [mode, props.policy.speak_mode, props.policy.voice_model, props.policy.enabled, props.policy.voice_unavailable]);
    useImperativeHandle(
      ref,
      () => ({
        streamPlayback: () => controller.current?.streamPlayback() ?? null,
        fallback: error => controller.current?.fallback(error) ?? false,
        isActive: () => !!controller.current?.isActive(),
        reply: async (text, audio) => {
          await controller.current?.reply(text, [], audio);
        },
        stop: () => controller.current?.stop(),
        wait: () => controller.current?.wait(),
      }),
      []
    );
    const config = () => ({
      opening: props.opening,
      mode,
      loop,
      readReplies: live || readReplies,
      speakMode: props.policy.speak_mode || 'browser',
      persona: props.policy.persona,
      lang: lang || navigator.language,
    });
    const change = (fn: () => void) => {
      controller.current?.stop();
      fn();
    };
    return (
      <section className="mt-3" aria-label="Voice controls" hidden={props.policy.enabled === false}>
        <div className="d-flex align-items-center gap-2 flex-wrap">
          <button
            type="button"
            className="btn btn-outline-secondary"
            disabled={(props.busy || props.policy.voice_unavailable) && !state.active}
            onClick={() =>
              state.active
                ? controller.current?.stop()
                : void controller.current?.start(config())
            }
          >
            <svg
              width="16"
              height="16"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              aria-hidden="true"
              className="me-2"
            >
              <rect x="9" y="2" width="6" height="12" rx="3" />
              <path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3m-4 0h8" />
            </svg>
            {state.active ? 'Stop voice' : 'Start voice'}
          </button>
          <button
            type="button"
            className="btn btn-link"
            hidden={live && !props.answerAudio}
            disabled={props.busy || state.active || !props.answer}
            onClick={() =>
              void controller.current?.read(props.answer, config(), [], props.answerAudio)
            }
          >
            Read reply
          </button>
          {state.active &&
            (mode === 'service' || live) &&
            state.canFinish && (
              <button
                type="button"
                className="btn btn-link"
                onClick={() => controller.current?.finish()}
              >
                Finish recording
              </button>
            )}
          {props.policy.voice_unavailable && <span role="status" className="small text-muted">
            Voice unavailable. You can type your question.
          </span>}
        </div>
        <details className="mt-2">
          <summary>Voice options</summary>
          <label className="d-block">
            <input
              type="checkbox"
              checked={loop}
              onChange={(e) => change(() => setLoop(e.target.checked))}
            />{' '}
            {live ? 'Listen again after each reply' : 'Send automatically when I finish speaking'}
          </label>
          {!live && <label className="d-block">
            <input
              type="checkbox"
              checked={readReplies}
              onChange={(e) => change(() => setReadReplies(e.target.checked))}
            />{' '}
            Read replies aloud
          </label>}
          {!live && mode !== 'service' && <label className="form-label mt-2">
            Language
            <select
              className="form-select"
              value={lang}
              onChange={(e) => change(() => setLang(e.target.value))}
            >
              <option value="">Browser language</option>
              <option value="en-US">English</option>
              <option value="es-US">Español</option>
              <option value="pt-BR">Português</option>
              <option value="fr-FR">Français</option>
              <option value="zh-CN">中文</option>
              <option value="ar-SA">العربية</option>
            </select>
          </label>}
        </details>
        <p className="small text-muted mt-2">
          {state.browserFallback ? 'Using browser voice for this session.' : (props.policy.live_input_rate || props.policy.voice_model === 'amazon-nova-2.5-sonic')
            ? 'The voice model receives microphone audio as you speak. Stop voice ends the connection.'
            : 'Speech may be processed by your browser’s or organization’s provider.'}{' '}
          Replies use a computer-generated voice.
        </p>
      </section>
    );
  }
);
export default AskLitVoiceControls;
