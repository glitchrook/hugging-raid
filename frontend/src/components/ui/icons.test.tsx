import { readFileSync, readdirSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import {
  AlertIcon,
  CalendarIcon,
  CheckIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  CloseIcon,
  CopyIcon,
  DiskIcon,
  DownloadIcon,
  EditIcon,
  ExternalIcon,
  HeartIcon,
  LockIcon,
  MoonIcon,
  PauseIcon,
  PlayIcon,
  PlusIcon,
  RefreshIcon,
  SearchIcon,
  SpinnerIcon,
  SunIcon,
  TrashIcon,
  UpdateIcon,
  WeightIcon,
} from "./icons";

const icons = {
  search: SearchIcon,
  plus: PlusIcon,
  trash: TrashIcon,
  play: PlayIcon,
  pause: PauseIcon,
  chevronRight: ChevronRightIcon,
  chevronLeft: ChevronLeftIcon,
  close: CloseIcon,
  sun: SunIcon,
  moon: MoonIcon,
  copy: CopyIcon,
  edit: EditIcon,
  external: ExternalIcon,
  refresh: RefreshIcon,
  update: UpdateIcon,
  disk: DiskIcon,
  check: CheckIcon,
  alert: AlertIcon,
  spinner: SpinnerIcon,
  download: DownloadIcon,
  heart: HeartIcon,
  lock: LockIcon,
  calendar: CalendarIcon,
  weight: WeightIcon,
};

const moduleDirectory = dirname(fileURLToPath(import.meta.url));
const sourceRoot = resolve(moduleDirectory, "..", "..");
const iconModule = join("components", "ui", "icons.tsx");

function sourceFiles(directory: string): string[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const path = join(directory, entry.name);
    if (entry.isDirectory()) {
      return sourceFiles(path);
    }
    if (entry.isFile() && /\.(?:tsx|ts)$/.test(entry.name)) {
      return [path];
    }
    return [];
  });
}

describe("the icon module", () => {
  it("exports the twenty-four named icons", () => {
    expect(Object.keys(icons)).toEqual([
      "search",
      "plus",
      "trash",
      "play",
      "pause",
      "chevronRight",
      "chevronLeft",
      "close",
      "sun",
      "moon",
      "copy",
      "edit",
      "external",
      "refresh",
      "update",
      "disk",
      "check",
      "alert",
      "spinner",
      "download",
      "heart",
      "lock",
      "calendar",
      "weight",
    ]);
  });

  it.each(Object.entries(icons))("%s renders one hidden stroked SVG", (_name, Icon) => {
    const { container } = render(<Icon />);
    const svg = container.querySelector("svg");
    expect(svg).not.toBeNull();
    expect(svg).toHaveAttribute("width", "20");
    expect(svg).toHaveAttribute("height", "20");
    expect(svg).toHaveAttribute("viewBox", "0 0 24 24");
    expect(svg).toHaveAttribute("fill", "none");
    expect(svg).toHaveAttribute("stroke", "currentColor");
    expect(svg).toHaveAttribute("stroke-width", "1.5");
    expect(svg).toHaveAttribute("stroke-linecap", "round");
    expect(svg).toHaveAttribute("stroke-linejoin", "round");
    expect(svg).toHaveAttribute("aria-hidden", "true");
    expect(svg).toHaveAttribute("focusable", "false");
  });

  it("honours the size prop", () => {
    const { container } = render(<SearchIcon size={16} />);

    const svg = container.querySelector("svg");
    expect(svg).toHaveAttribute("width", "16");
    expect(svg).toHaveAttribute("height", "16");
  });

  it("fills no shape except the spinner's dot", () => {
    const { container } = render(
      <>
        <SearchIcon />
        <PlusIcon />
        <TrashIcon />
        <PlayIcon />
        <PauseIcon />
        <ChevronRightIcon />
        <ChevronLeftIcon />
        <CloseIcon />
        <SunIcon />
        <MoonIcon />
        <CopyIcon />
        <EditIcon />
        <ExternalIcon />
        <RefreshIcon />
        <UpdateIcon />
        <CheckIcon />
        <AlertIcon />
        <DownloadIcon />
        <HeartIcon />
        <LockIcon />
        <CalendarIcon />
        <WeightIcon />
      </>,
    );
    const spinner = render(<SpinnerIcon />);
    const dot = spinner.container.querySelectorAll("svg *[fill]")[0];

    expect(container.querySelectorAll("svg *[fill]")).toHaveLength(0);
    expect(dot).not.toBeUndefined();
    expect(dot).toHaveAttribute("fill", "currentColor");
    expect(dot).toHaveAttribute("stroke", "none");
  });

  it("allows inline SVG only in the icon module", () => {
    const offenders = sourceFiles(sourceRoot)
      .filter((file) => relative(sourceRoot, file) !== iconModule)
      .map((file) => [relative(sourceRoot, file), readFileSync(file, "utf-8")] as const)
      .filter(([, source]) => source.includes("<" + "svg"));

    expect(offenders.map(([file]) => file)).toEqual([]);
  });
});
