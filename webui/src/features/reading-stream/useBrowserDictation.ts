import { useLayoutEffect, useRef, useState } from "react";

type SpeechResultEvent = {
  resultIndex: number;
  results: ArrayLike<{isFinal: boolean; 0: {transcript: string}}>;
};
type Recognition = {
  lang: string; continuous: boolean; interimResults: boolean;
  onstart: (() => void) | null;
  onend: (() => void) | null;
  onerror: ((event: {error: string}) => void) | null;
  onresult: ((event: SpeechResultEvent) => void) | null;
  start: () => void; stop: () => void; abort: () => void;
};
type SpeechWindow = Window & {
  SpeechRecognition?: new () => Recognition;
  webkitSpeechRecognition?: new () => Recognition;
};
type State = "idle" | "starting" | "listening" | "stopping";

// Browser-owned speech processing is opt-in at the caller; no model/API fallback.
export function useBrowserDictation(onText: (text: string) => void) {
  const browser = typeof window === "undefined" ? undefined : window as SpeechWindow;
  const Constructor = browser?.SpeechRecognition ?? browser?.webkitSpeechRecognition;
  const active = useRef<Recognition | null>(null);
  const append = useRef(onText);
  const [state, setState] = useState<State>("idle");
  const [error, setError] = useState<string>();
  useLayoutEffect(() => { append.current = onText; });

  function detach(recognition: Recognition) {
    if (active.current === recognition) active.current = null;
    recognition.onstart = recognition.onend = recognition.onerror = recognition.onresult = null;
  }
  useLayoutEffect(() => () => {
    const recognition = active.current;
    if (recognition) {
      detach(recognition);
      recognition.abort();
    }
  }, []);

  function start() {
    if (!Constructor || active.current) return;
    setError(undefined);
    let recognition: Recognition | undefined;
    try {
      recognition = new Constructor();
      const session = recognition;
      active.current = session;
      session.lang = document.documentElement.lang || navigator.language;
      session.continuous = true;
      session.interimResults = false;
      const accepted = new Set<number>();
      session.onstart = () => { if (active.current === session) setState("listening"); };
      session.onend = () => {
        if (active.current !== session) return;
        detach(session); setState("idle");
      };
      session.onerror = event => {
        if (active.current !== session) return;
        const reasons: Record<string,string> = {
          "not-allowed": "Microphone or speech permission was denied",
          "service-not-allowed": "Browser speech service is not allowed",
          "audio-capture": "No microphone is available",
          "network": "The browser speech service could not connect",
          "no-speech": "No speech was detected",
          "language-not-supported": "The browser does not support this speech language",
          "aborted": "Browser dictation was interrupted",
        };
        detach(session); session.abort(); setState("idle");
        setError(`${reasons[event.error] ?? "Browser dictation failed"} (${event.error}).`);
      };
      session.onresult = event => {
        if (active.current !== session) return;
        const text: string[] = [];
        for (let i = event.resultIndex; i < event.results.length; i++) {
          const result = event.results[i];
          if (!result.isFinal || accepted.has(i)) continue;
          accepted.add(i);
          if (result[0].transcript.trim()) text.push(result[0].transcript.trim());
        }
        if (text.length) append.current(text.join(" "));
      };
      setState("starting");
      session.start();
    } catch (cause) {
      if (recognition) detach(recognition);
      setState("idle");
      setError(`Could not start browser dictation: ${cause instanceof Error ? cause.message : String(cause)}`);
    }
  }
  function stop() {
    const recognition = active.current;
    if (!recognition || state === "stopping") return;
    try {
      setState("stopping");
      recognition.stop();
    } catch (cause) {
      detach(recognition); recognition.abort(); setState("idle");
      setError(`Could not finish browser dictation: ${cause instanceof Error ? cause.message : String(cause)}`);
    }
  }
  return {supported: !!Constructor, state, error, start, stop};
}
