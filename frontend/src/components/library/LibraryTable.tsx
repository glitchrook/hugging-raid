import type { ModelCard } from "../../api/endpoints";
import { t } from "../../i18n";
import type { Sort, SortDirection } from "../../libraryView";
import type { Route } from "../../navigation";
import { Button } from "../ui/Button";
import { ChevronRightIcon } from "../ui/icons";
import { ModelRow } from "./ModelRow";

export type SortableColumn = "name" | "laboratory" | "size" | "state";

const columns: Array<{ key: SortableColumn; label: string }> = [
  { key: "name", label: t.library.table.name },
  { key: "laboratory", label: t.library.table.laboratory },
  { key: "size", label: t.library.table.size },
  { key: "state", label: t.library.table.status },
];

type LibraryTableProps = {
  models: ModelCard[];
  sort: Sort;
  sortDirection: SortDirection;
  onSort: (column: SortableColumn) => void;
  onOpen: (dirName: string) => void;
  onNavigate: (route: Route) => void;
  onChanged: () => void;
};

/** The table from 800px up, with sortable data columns. */
export function LibraryTable({
  models,
  sort,
  sortDirection,
  onSort,
  onOpen,
  onNavigate,
  onChanged,
}: LibraryTableProps) {
  return (
    // No caption on the screen (owner, 2026-12-11: the sentence said nothing);
    // the same words stay the table's accessible name.
    <table className="library-table" aria-label={t.library.table.caption}>
      <thead>
        <tr>
          {columns.map((column) => {
            const active = sort === column.key;
            const ariaSort = active
              ? sortDirection === "asc"
                ? "ascending"
                : "descending"
              : "none";
            return (
              <th key={column.key} scope="col" aria-sort={ariaSort}>
                <Button
                  type="button"
                  variant="ghost"
                  className="table-sort-button"
                  data-sort-active={active ? "true" : undefined}
                  data-sort-dir={active ? sortDirection : undefined}
                  onClick={() => onSort(column.key)}
                >
                  <span>{column.label}</span>
                  <span className="sort-icon" aria-hidden="true">
                    <ChevronRightIcon size={14} />
                  </span>
                </Button>
              </th>
            );
          })}
          <th scope="col">{t.library.table.actions}</th>
        </tr>
      </thead>
      <tbody>
        {models.map((model) => (
          <ModelRow
            key={model.dir_name}
            model={model}
            onOpen={onOpen}
            onNavigate={onNavigate}
            onChanged={onChanged}
          />
        ))}
      </tbody>
    </table>
  );
}
