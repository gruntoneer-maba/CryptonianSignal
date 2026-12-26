/** Moving pictures are a luxury. On a phone that can't keep up they would slow everything else down, so then they stop. */
import { useEffect, useState } from "preact/hooks";

/** True when the usual gap between two pictures is so long that the phone draws fewer than 25 a second. */
export function struggling(gaps: number[]): boolean {
  const sorted = [...gaps].sort((a, b) => a - b);
  return sorted.length >= 5 && sorted[Math.floor(sorted.length / 2)]! > 40;
}

let slow = false;                                  // once per start of the app: it won't get a faster phone by looking again

/** Whether the first screen may move. Looks at three seconds of pictures, after the screen has had a second to settle. */
export function usePace(wanted: boolean): boolean {
  const [calm, setCalm] = useState(slow);
  useEffect(() => {
    if (!wanted || slow || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    let frame = 0, last = 0;
    const gaps: number[] = [], begin = performance.now() + 1000;
    const step = (now: number) => {
      if (last && now > begin && now - last < 2000) gaps.push(now - last);      // a longer gap means the app was in the background
      last = now;
      if (now < begin + 3000) { frame = requestAnimationFrame(step); return; }
      slow = struggling(gaps);
      console.info(`pace: ${gaps.length} pictures in 3 seconds, ${slow ? "too slow, so nothing moves" : "fine"}`);
      setCalm(slow);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [wanted]);
  const moves = wanted && !calm;
  useEffect(() => { document.documentElement.dataset.motion = moves ? "on" : "off"; }, [moves]);
  return moves;
}
