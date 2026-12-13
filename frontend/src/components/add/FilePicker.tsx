import { useId, useState } from "react";
import type { PrepareResponse } from "../../api/endpoints";
import { fileName } from "../../format";
import { formatBytes, t } from "../../i18n";
import { Button } from "../ui/Button";
import { Checkbox } from "../ui/Checkbox";
import { IconButton } from "../ui/IconButton";
import { CheckIcon, ChevronRightIcon, CloseIcon } from "../ui/icons";

type FilePickerProps = {
  files: PrepareResponse["files"];
  selected: string[];
  onSelected: (paths: string[]) => void;
};

/**
 * Choose the files to archive.
 *
 * From 800px up a file is one row: name, then its size. Below that the name
 * is cut to one line and the size goes beneath it, with the shortened hash the
 * Hub states for the file when it states one. The stylesheet chooses, so the
 * selection survives a resize untouched.
 */
export function FilePicker({ files, selected, onSelected }: FilePickerProps) {
  const [open, setOpen] = useState(false);
  const fileListId = useId();

  return (
    <section className="file-disclosure">
      <h3 className="file-heading">
        <Button
          variant="ghost"
          className="file-disclosure-toggle"
          icon={<ChevronRightIcon />}
          aria-expanded={open}
          aria-controls={fileListId}
          onClick={() => setOpen((current) => !current)}
        >
          {t.hub.filesDisclosure(selected.length, files.length)}
        </Button>
      </h3>
      {open && (
        <div id={fileListId} className="file-picker-region">
          <p className="select-controls">
            <IconButton
              icon={<CheckIcon />}
              label={t.hub.selectAll}
              onClick={() => onSelected(files.map((file) => file.path))}
            />
            <IconButton
              icon={<CloseIcon />}
              label={t.hub.selectNone}
              onClick={() => onSelected([])}
            />
          </p>
          <ul className="file-picker">
            {files.map((file) => (
              <li key={file.path}>
                <label>
                  <Checkbox
                    checked={selected.includes(file.path)}
                    onChange={(event) => {
                      onSelected(
                        event.target.checked
                          ? [...selected, file.path]
                          : selected.filter((path) => path !== file.path),
                      );
                    }}
                  />
                  <span className="mono file-picker-name" title={file.path}>
                    {fileName(file.path)}
                  </span>
                  <span className="file-picker-meta">
                    <span className="file-picker-size">{formatBytes(file.size)}</span>
                    {file.sha256 != null && file.sha256 !== "" && (
                      <span className="file-picker-hash">
                        <span aria-hidden="true">{t.detail.metaSeparator}</span>{" "}
                        <span className="mono" title={file.sha256}>
                          {t.states.shortRevision(file.sha256)}
                        </span>
                      </span>
                    )}
                  </span>
                </label>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
