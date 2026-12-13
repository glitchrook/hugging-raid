import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { t } from "../../i18n";

type OverflowTextProps = {
  text: ReactNode;
  /** How many lines are shown before the rest waits behind "Show more". */
  lines?: number;
};

/**
 * A server sentence, written out in full, but folded after `lines` lines when
 * it is longer than that. The fold appears only if the text really does not
 * fit: the text is measured, so a short sentence never gets a "Show more"
 * that opens on nothing (owner, 2026-12-11).
 */
export function OverflowText({ text, lines = 5 }: OverflowTextProps) {
  const ref = useRef<HTMLParagraphElement>(null);
  const [overflowing, setOverflowing] = useState(false);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    const element = ref.current;
    // The initial measurement is the observer's own first call: nothing is
    // set in the body of the effect.
    if (element === null || typeof ResizeObserver === "undefined") {
      return;
    }
    const measure = () => {
      setOverflowing(element.scrollHeight > element.clientHeight + 1);
    };
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  if (open) {
    return <p className="overflow-text">{text}</p>;
  }
  return (
    <>
      <p
        ref={ref}
        className={overflowing ? "overflow-text is-folded" : "overflow-text"}
        style={overflowing ? { WebkitLineClamp: lines } : undefined}
      >
        {text}
      </p>
      {overflowing && (
        <details className="overflow-more" onToggle={(event) => setOpen(event.currentTarget.open)}>
          <summary>{t.errors.showMore}</summary>
        </details>
      )}
    </>
  );
}
