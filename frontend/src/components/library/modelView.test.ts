import { describe, expect, it } from "vitest";
import type { ModelCard } from "../../api/endpoints";
import type { JobEntry, JobEntryKind } from "../../jobs/store";
import { t } from "../../i18n";
import {
  canUpdateArchive,
  displayModelState,
  liveModelState,
  liveStateLabel,
  splitModelName,
} from "./modelView";

function model(state: ModelCard["state"], partial: boolean | null): ModelCard {
  return { state, partial } as ModelCard;
}

function entry(kind: JobEntryKind): JobEntry {
  return {
    repoId: "org/model",
    dirName: "org--model",
    kind,
    job: null,
    error: null,
    pausing: false,
  };
}

const partial = model("complete", true);

describe("displayModelState", () => {
  it("is one state, and partial only for a complete archive with a selection", () => {
    expect(displayModelState(partial)).toBe("partial");
    expect(displayModelState(model("complete", false))).toBe("complete");
    expect(displayModelState(model("complete", null))).toBe("complete");
    expect(displayModelState(model("incomplete", true))).toBe("incomplete");
  });
});

describe("liveModelState", () => {
  it("keeps a partial archive partial when nothing or a stopped job is live", () => {
    expect(liveModelState(partial, null)).toBe("partial");
    expect(liveModelState(partial, entry("failed"))).toBe("partial");
    expect(liveModelState(partial, entry("paused"))).toBe("partial");
    expect(liveModelState(partial, entry("complete"))).toBe("partial");
  });

  it("shows a partial archive as at work while its job runs", () => {
    for (const kind of ["connecting", "live", "reconnecting"] as const) {
      expect(liveModelState(partial, entry(kind))).toBe("in_progress");
    }
  });

  it("lets a finished job complete an archive that was not partial", () => {
    expect(liveModelState(model("in_progress", null), entry("complete"))).toBe("complete");
    expect(liveModelState(model("in_progress", null), entry("failed"))).toBe("incomplete");
  });
});

describe("liveStateLabel", () => {
  const unfinished = model("incomplete", false);

  it("says what a running job is doing, never Incomplete", () => {
    expect(liveStateLabel(unfinished, entry("connecting"))).toBe(t.states.downloading);
    expect(liveStateLabel(unfinished, entry("live"))).toBe(t.states.downloading);
    expect(liveStateLabel(unfinished, entry("reconnecting"))).toBe(t.states.downloading);
    expect(liveStateLabel(partial, entry("live"))).toBe(t.states.downloading);
    expect(liveStateLabel(unfinished, entry("live"))).not.toBe(t.states.modelState("incomplete"));
  });

  it("says Updating for an Update", () => {
    const updating = { ...entry("live"), job: { is_update: true } as JobEntry["job"] };

    expect(liveStateLabel(partial, updating)).toBe(t.states.updating);
    expect(liveStateLabel(unfinished, updating)).toBe(t.states.updating);
  });

  it("says Pausing from the click, whatever the job is", () => {
    const pausing = { ...entry("live"), pausing: true };

    expect(liveStateLabel(unfinished, pausing)).toBe(t.job.pausing);
    expect(liveStateLabel(partial, pausing)).toBe(t.job.pausing);
  });

  it("says Paused or Failed once the job has stopped", () => {
    expect(liveStateLabel(unfinished, entry("paused"))).toBe(t.states.paused);
    expect(liveStateLabel(unfinished, entry("failed"))).toBe(t.states.failed);
    // Without a live entry, the detail's own last job status is read.
    expect(liveStateLabel(unfinished, null, "paused")).toBe(t.states.paused);
    expect(liveStateLabel(unfinished, null, "failed")).toBe(t.states.failed);
    expect(liveStateLabel(unfinished, null, null)).toBe(t.states.modelState("incomplete"));
  });

  it("keeps the archive's own state for a finished one", () => {
    expect(liveStateLabel(partial, entry("live"))).toBe(t.states.downloading);
    expect(liveStateLabel(partial, null)).toBe(t.states.modelState("partial"));
    // The old revision is still archived, but its Update sits paused.
    expect(liveStateLabel(model("complete", false), entry("paused"))).toBe(t.states.paused);
    expect(liveStateLabel(model("complete", false), entry("failed"))).toBe(
      t.states.modelState("complete"),
    );
  });

  describe("canUpdateArchive", () => {
    const complete = model("complete", false);

    it("needs a finished archive", () => {
      expect(canUpdateArchive(complete, null)).toBe(true);
      expect(canUpdateArchive(partial, null)).toBe(true);
      expect(canUpdateArchive(unfinished, null)).toBe(false);
      expect(canUpdateArchive(unfinished, entry("failed"))).toBe(false);
    });

    it("refuses while the job runs, is pausing or sits paused", () => {
      expect(canUpdateArchive(complete, entry("live"))).toBe(false);
      expect(canUpdateArchive(complete, entry("connecting"))).toBe(false);
      expect(canUpdateArchive({ ...complete, state: "incomplete" }, entry("live"))).toBe(false);
      expect(canUpdateArchive(complete, { ...entry("live"), pausing: true })).toBe(false);
      expect(canUpdateArchive(complete, entry("paused"))).toBe(false);
      expect(canUpdateArchive(complete, null, "paused")).toBe(false);
    });

    it("is offered again after a failed Update", () => {
      expect(canUpdateArchive(complete, entry("failed"))).toBe(true);
    });
  });
});
describe("splitModelName", () => {
  it("splits laboratory and model name around the first slash", () => {
    expect(splitModelName("qwen/qwen4-35b-a3b", "qwen--qwen4-35b-a3b")).toEqual({
      fullName: "qwen/qwen4-35b-a3b",
      laboratory: "qwen",
      modelName: "qwen4-35b-a3b",
    });
  });

  it("falls back to dirName with no laboratory when repo_id is missing", () => {
    expect(splitModelName(null, "qwen--qwen4-35b-a3b")).toEqual({
      fullName: "qwen--qwen4-35b-a3b",
      laboratory: null,
      modelName: "qwen--qwen4-35b-a3b",
    });
  });
});

describe("a job that waits for the download hours (D31)", () => {
  it("says Scheduled or Suspended, from the live entry or the row's own status", () => {
    const unfinished = model("incomplete", false);
    expect(liveStateLabel(unfinished, entry("scheduled"))).toBe(t.states.scheduled);
    expect(liveStateLabel(unfinished, entry("suspended"))).toBe(t.states.suspended);
    expect(liveStateLabel(unfinished, null, "scheduled")).toBe(t.states.scheduled);
    // A suspended Update leaves its archive complete; the badge says what the job does.
    expect(liveStateLabel(model("complete", false), entry("suspended"))).toBe(t.states.suspended);
  });

  it("keeps the archive's state and offers neither Update nor the check", () => {
    const complete = model("complete", false);
    expect(liveModelState(complete, entry("suspended"))).toBe("complete");
    expect(liveModelState(model("incomplete", false), entry("scheduled"))).toBe("incomplete");
    expect(canUpdateArchive(complete, entry("scheduled"))).toBe(false);
    expect(canUpdateArchive(complete, entry("suspended"))).toBe(false);
    expect(canUpdateArchive(complete, null, "suspended")).toBe(false);
    // Once it began, the usual rule answers again.
    expect(canUpdateArchive(complete, entry("paused"))).toBe(false);
    expect(canUpdateArchive(complete, entry("failed"))).toBe(true);
  });
});
