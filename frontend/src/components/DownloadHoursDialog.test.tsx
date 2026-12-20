import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { DownloadHours } from "../api/endpoints";
import { jsonResponse, mockApi } from "../testSupport";
import { t } from "../i18n";
import { DownloadHoursDialog } from "./DownloadHoursDialog";

const closed: DownloadHours = {
  start: "22:00",
  end: "04:00",
  enabled: true,
  open: false,
  zone: {
    name: "Europe/Amsterdam",
    known: true,
    now: "2026-06-08T14:00:00+00:00",
    utc_offset_minutes: 120,
  },
  next_change: "2026-06-08T22:00:00+02:00",
};

const disabled: DownloadHours = {
  ...closed,
  start: "00:00",
  end: "00:00",
  enabled: false,
  open: true,
  next_change: null,
};

function answer(hours: DownloadHours) {
  return () => jsonResponse(hours);
}

afterEach(() => {
  vi.clearAllMocks();
});

describe("the download hours dialog", () => {
  it("is a modal named by its title, with the saved hours and the zone", async () => {
    mockApi({ "GET /api/download-hours": answer(closed) });
    render(<DownloadHoursDialog open onClose={() => undefined} />);

    const dialog = await screen.findByRole("dialog", { name: t.hours.title });
    expect(dialog).toBeInTheDocument();
    const checkbox = screen.getByRole("checkbox", { name: t.hours.enable }) as HTMLInputElement;
    await waitFor(() => expect(checkbox.checked).toBe(true));
    expect((screen.getByLabelText(t.hours.from) as HTMLInputElement).value).toBe("22:00");
    expect((screen.getByLabelText(t.hours.to) as HTMLInputElement).value).toBe("04:00");
    expect(screen.getByText(/Europe\/Amsterdam \(UTC\+2\)/)).toBeInTheDocument();
    // 14:00 UTC on a clock two hours ahead, in the UI locale.
    expect(screen.getByText(new RegExp(`${t.hours.nowClosed("4:00 PM")}$`))).toBeInTheDocument();
    // Nothing changed yet, so Apply is greyed out.
    expect(screen.getByRole("button", { name: t.hours.apply })).toBeDisabled();
  });

  it("turning the schedule on offers midnight to six", async () => {
    mockApi({ "GET /api/download-hours": answer(disabled) });
    render(<DownloadHoursDialog open onClose={() => undefined} />);
    const checkbox = screen.getByRole("checkbox", { name: t.hours.enable });
    await waitFor(() => expect(checkbox).toBeEnabled());
    expect((screen.getByLabelText(t.hours.from) as HTMLInputElement).disabled).toBe(true);

    fireEvent.click(checkbox);

    const from = screen.getByLabelText(t.hours.from) as HTMLInputElement;
    expect(from.disabled).toBe(false);
    expect(from.value).toBe("00:00");
    expect((screen.getByLabelText(t.hours.to) as HTMLInputElement).value).toBe("06:00");
    expect(screen.getByText(new RegExp(`${t.hours.nowAlways("4:00 PM")}$`))).toBeInTheDocument();
    expect(screen.getByRole("button", { name: t.hours.apply })).toBeEnabled();
  });

  it("saves only on Apply, then greys Apply out again", async () => {
    const saved = { ...closed, start: "23:00" };
    const requests = mockApi({
      "GET /api/download-hours": answer(closed),
      "PUT /api/download-hours": () => jsonResponse(saved),
    });
    render(<DownloadHoursDialog open onClose={() => undefined} />);
    const from = (await screen.findByLabelText(t.hours.from)) as HTMLInputElement;
    await waitFor(() => expect(from.disabled).toBe(false));
    expect(requests.map((request) => request.method)).toEqual(["GET"]);

    fireEvent.change(from, { target: { value: "23:00" } });
    fireEvent.click(screen.getByRole("button", { name: t.hours.apply }));

    await waitFor(() => {
      expect((screen.getByLabelText(t.hours.from) as HTMLInputElement).value).toBe("23:00");
    });
    expect(requests[1]?.method).toBe("PUT");
    expect(requests[1]?.body).toEqual({ start: "23:00", end: "04:00" });
    expect(screen.getByRole("button", { name: t.hours.apply })).toBeDisabled();
  });

  it("two equal times are applied as no schedule", async () => {
    const requests = mockApi({
      "GET /api/download-hours": answer(closed),
      "PUT /api/download-hours": answer(disabled),
    });
    render(<DownloadHoursDialog open onClose={() => undefined} />);
    const to = (await screen.findByLabelText(t.hours.to)) as HTMLInputElement;
    await waitFor(() => expect(to.disabled).toBe(false));

    fireEvent.change(to, { target: { value: "22:00" } });
    fireEvent.click(screen.getByRole("button", { name: t.hours.apply }));

    await waitFor(() => {
      expect(screen.getByRole("checkbox", { name: t.hours.enable })).not.toBeChecked();
    });
    expect(requests[1]?.body).toEqual({ start: "00:00", end: "00:00" });
    expect((screen.getByLabelText(t.hours.from) as HTMLInputElement).value).toBe("00:00");
  });

  it("Close, Escape and the backdrop close without saving an edit", async () => {
    const requests = mockApi({ "GET /api/download-hours": answer(closed) });
    const onClose = vi.fn();
    const { unmount } = render(<DownloadHoursDialog open onClose={onClose} />);
    const from = (await screen.findByLabelText(t.hours.from)) as HTMLInputElement;
    await waitFor(() => expect(from.disabled).toBe(false));
    fireEvent.change(from, { target: { value: "21:00" } });

    fireEvent.click(screen.getByRole("button", { name: t.hours.close }));
    expect(onClose).toHaveBeenCalledTimes(1);
    // Escape: the browser fires `cancel` on an open modal dialog.
    fireEvent(screen.getByRole("dialog"), new Event("cancel", { bubbles: true, cancelable: true }));
    expect(onClose).toHaveBeenCalledTimes(2);
    fireEvent.click(screen.getByRole("dialog"));
    expect(onClose).toHaveBeenCalledTimes(3);
    expect(requests.map((request) => request.method)).toEqual(["GET"]);
    unmount();
  });

  it("says when TZ names no zone the container knows", async () => {
    mockApi({
      "GET /api/download-hours": answer({
        ...closed,
        zone: { ...closed.zone, known: false, name: "Mars/Olympus_Mons", utc_offset_minutes: 0 },
      }),
    });
    render(<DownloadHoursDialog open onClose={() => undefined} />);

    expect(await screen.findByText(/Mars\/Olympus_Mons/)).toBeInTheDocument();
  });

  it("a read that fails is a notice with Retry", async () => {
    let fail = true;
    mockApi({
      "GET /api/download-hours": () =>
        fail
          ? jsonResponse(
              { error: { code: "internal_server_error", message: "x", retryable: true } },
              500,
            )
          : jsonResponse(closed),
    });
    render(<DownloadHoursDialog open onClose={() => undefined} />);
    expect(await screen.findByText(t.hours.loadError)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: t.hours.apply })).toBeDisabled();

    fail = false;
    fireEvent.click(screen.getByRole("button", { name: t.states.retry }));

    await waitFor(() =>
      expect((screen.getByLabelText(t.hours.from) as HTMLInputElement).value).toBe("22:00"),
    );
  });
});
