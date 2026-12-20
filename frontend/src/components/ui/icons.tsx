import type { ReactNode } from "react";

export type IconProps = {
  size?: number;
};

type IconDrawingProps = IconProps & {
  children: ReactNode;
};

function Icon({ size = 20, children }: IconDrawingProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {children}
    </svg>
  );
}

export function SearchIcon({ size }: IconProps) {
  return (
    <Icon size={size}>
      <circle cx="11" cy="11" r="5" />
      <path d="M15 15 19 19" />
    </Icon>
  );
}

export function PlusIcon({ size }: IconProps) {
  return (
    <Icon size={size}>
      <path d="M12 7v10M7 12h10" />
    </Icon>
  );
}

export function TrashIcon({ size }: IconProps) {
  return (
    <Icon size={size}>
      <path d="M10 6.5h4" />
      <path d="M8 8.5h8v9a2 2 0 0 1-2 2h-4a2 2 0 0 1-2-2v-9Z" />
      <path d="M10.5 11.5v4M13.5 11.5v4" />
    </Icon>
  );
}

export function PlayIcon({ size }: IconProps) {
  return (
    <Icon size={size}>
      <path d="M10 7.5v9l7.5-4.5L10 7.5Z" />
    </Icon>
  );
}

export function PauseIcon({ size }: IconProps) {
  return (
    <Icon size={size}>
      <path d="M9.5 7.5v9M14.5 7.5v9" />
    </Icon>
  );
}

export function ChevronRightIcon({ size }: IconProps) {
  return (
    <Icon size={size}>
      <path d="M9.5 6.5l5 5.5-5 5.5" />
    </Icon>
  );
}

export function ChevronLeftIcon({ size }: IconProps) {
  return (
    <Icon size={size}>
      <path d="M14.5 6.5l-5 5.5 5 5.5" />
    </Icon>
  );
}

export function CloseIcon({ size }: IconProps) {
  return (
    <Icon size={size}>
      <path d="M7.5 7.5l9 9M16.5 7.5l-9 9" />
    </Icon>
  );
}

export function SunIcon({ size }: IconProps) {
  return (
    <Icon size={size}>
      <circle cx="12" cy="12" r="3.75" />
      <path d="M12 4.5v2M12 17.5v2M4.5 12h2M17.5 12h2M6.75 6.75l1.4 1.4M15.85 15.85l1.4 1.4M17.25 6.75l-1.4 1.4M8.15 15.85l-1.4 1.4" />
    </Icon>
  );
}

export function MoonIcon({ size }: IconProps) {
  return (
    <Icon size={size}>
      <path d="M17 14.2A7 7 0 0 1 9.8 7a7 7 0 1 0 7.2 7.2Z" />
    </Icon>
  );
}

export function CopyIcon({ size }: IconProps) {
  return (
    <Icon size={size}>
      <rect x="9" y="9" width="10" height="10" rx="2" />
      <path d="M5 15V7a2 2 0 0 1 2-2h8" />
    </Icon>
  );
}

export function EditIcon({ size }: IconProps) {
  return (
    <Icon size={size}>
      <path d="M14.5 5.5 18.5 9.5 9 19H5v-4ZM13 7l4 4" />
    </Icon>
  );
}

export function ExternalIcon({ size }: IconProps) {
  return (
    <Icon size={size}>
      <path d="M14 5h5v5M19 5 11 13" />
      <path d="M17 14.5V18a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h3.5" />
    </Icon>
  );
}

/** A hard drive: the archive's own disks, which a real scan reads. */
export function DiskIcon({ size }: IconProps) {
  return (
    <Icon size={size}>
      <path d="M5 9.5 8 4h8l3 5.5" />
      <rect x="3" y="9.5" width="18" height="8" rx="2" />
      <path d="M7 13.5h4" />
      <circle cx="16.5" cy="13.5" r=".9" />
    </Icon>
  );
}

export function RefreshIcon({ size }: IconProps) {
  return (
    <Icon size={size}>
      <path d="M20 12a8 8 0 1 1-2.7-6" />
      <path d="M20 4.5v4h-4" />
    </Icon>
  );
}

/** Sync with upstream: distinct from RefreshIcon, which checks for updates. */
export function UpdateIcon({ size }: IconProps) {
  return (
    <Icon size={size}>
      <path d="M7 16.5H6a4 4 0 0 1-.5-7.95A5.5 5.5 0 0 1 16.3 7.5a3.5 3.5 0 0 1 1.7 6.55" />
      <path d="M12 11v8" />
      <path d="m9.5 16.5 2.5 2.5 2.5-2.5" />
    </Icon>
  );
}

export function CheckIcon({ size }: IconProps) {
  return (
    <Icon size={size}>
      <path d="M5.5 12.5l4.5 4.5 8.5-9" />
    </Icon>
  );
}

export function AlertIcon({ size }: IconProps) {
  return (
    <Icon size={size}>
      <path d="M12 5.5 20 18.5H4L12 5.5Z" />
      <path d="M12 10.5v4M12 16.75h.01" />
    </Icon>
  );
}

export function SpinnerIcon({ size }: IconProps) {
  return (
    <Icon size={size}>
      <path d="M12 4.5a7.5 7.5 0 1 1-6.9 4.6" />
      <circle cx="12" cy="12" r="1.25" fill="currentColor" stroke="none" />
    </Icon>
  );
}

export function DownloadIcon({ size }: IconProps) {
  return (
    <Icon size={size}>
      <path d="M12 5v10" />
      <path d="M8 11.5 12 15.5 16 11.5" />
      <path d="M5 18.5h14" />
    </Icon>
  );
}

export function HeartIcon({ size }: IconProps) {
  return (
    <Icon size={size}>
      <path d="M12 17.5c-3.4-2.3-5.5-4.2-5.5-6.7A3.25 3.25 0 0 1 12 8.2a3.25 3.25 0 0 1 5.5 2.6c0 2.5-2.1 4.4-5.5 6.7Z" />
    </Icon>
  );
}

export function LockIcon({ size }: IconProps) {
  return (
    <Icon size={size}>
      <rect x="5.5" y="10.5" width="13" height="9" rx="2" />
      <path d="M8.5 10.5V8a3.5 3.5 0 0 1 7 0v2.5" />
    </Icon>
  );
}

export function CalendarIcon({ size }: IconProps) {
  return (
    <Icon size={size}>
      <rect x="4.5" y="6" width="15" height="14" rx="2" />
      <path d="M8 4v4M16 4v4M4.5 10.5h15" />
    </Icon>
  );
}

/** A clock: the download hours (D30), and a job that waits for them. */
export function ClockIcon({ size }: IconProps) {
  return (
    <Icon size={size}>
      <circle cx="12" cy="12" r="8.5" />
      <path d="M12 7.5V12l3 2" />
    </Icon>
  );
}

export function WeightIcon({ size }: IconProps) {
  return (
    <Icon size={size}>
      <path d="M7 9v6M17 9v6M7 12h10M4.5 9.5v5M19.5 9.5v5" />
    </Icon>
  );
}
