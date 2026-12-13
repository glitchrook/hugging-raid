export type SpinnerProps = {
  label: string;
  className?: string;
};

/** A loading state that says what it is waiting for. */
export function Spinner({ label, className }: SpinnerProps) {
  return (
    <span className={["spinner", className].filter(Boolean).join(" ")} role="status">
      <span className="spinner-mark" aria-hidden="true" />
      <span>{label}</span>
    </span>
  );
}
