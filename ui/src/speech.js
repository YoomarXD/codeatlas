import { useEffect, useState } from "react";

const LATE = 12000; // A voice that has not started by now has failed

/** A text read aloud. It is made at once, and pausing keeps its place. */
export function reading(text) {
  const audio = new Audio("/api/voice/say?text=" + encodeURIComponent(text));
  audio.preload = "auto";
  return {
    /** Says how it went, once: "ended", "blocked" until somebody clicks, or "failed". Returns how to pause it. */
    play(done) {
      const pause = () => {
        clearTimeout(late);
        audio.onended = audio.onerror = audio.onplaying = null;
        audio.pause();
      };
      let told = false;
      const tell = (how) => {
        if (told) return;
        told = true;
        pause();
        done(how);
      };
      const late = setTimeout(() => tell("failed"), LATE);
      audio.onplaying = () => clearTimeout(late);
      audio.onended = () => tell("ended");
      audio.onerror = () => tell("failed");
      if (audio.error) audio.load();
      audio.play().catch((error) => error.name !== "AbortError" && tell(error.name === "NotAllowedError" ? "blocked" : "failed"));
      return () => {
        told = true;
        pause();
      };
    },
  };
}

/** The voice of this window, or why it has none. Undefined while it finds out. Only one open window speaks. */
export function useReader(wanted) {
  const [voice, setVoice] = useState();
  useEffect(() => {
    if (!wanted) return;
    let gone = false;
    let release;
    const held = new Promise((done) => (release = done));
    const settle = (value) => gone || setVoice(value);
    (async () => {
      try {
        const { voice: name } = await (await fetch("/api/voice/voice")).json();
        if (!name) return settle({ why: "No voice is installed, so tours run on a timer" });
        if (gone || !navigator.locks) return settle({ name });
        await navigator.locks.request("codeatlas-speech", { ifAvailable: true }, (lock) => {
          settle(lock ? { name } : { why: "Another CodeAtlas window is reading aloud" });
          return lock && held;
        });
      } catch {
        settle({ why: "The voice did not answer, so this tour runs on a timer" });
      }
    })();
    return () => {
      gone = true;
      release();
      setVoice();
    };
  }, [wanted]);
  return wanted ? voice : { why: "Spoken tours are off" };
}

/** Ask about the stop on screen. A listening assistant answers, or else the local model. */
export async function ask(body, signal) {
  const response = await fetch("/api/voice/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  const answer = await response.json().catch(() => ({ text: `CodeAtlas failed (${response.status})` }));
  return { ...answer, ok: response.ok };
}
