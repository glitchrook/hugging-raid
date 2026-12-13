import { NO_VALUE, DEFAULT_SEARCH_SORT, taskHueStyle } from "../../addView";
import type { SearchSort } from "../../addView";
import { t } from "../../i18n";
import type { Route } from "../../navigation";
import { Field } from "../ui/Field";
import { Select } from "../ui/Select";

type AddToolbarProps = {
  query: string;
  sort: SearchSort;
  library: string;
  task: string;
  libraryOptions: string[];
  taskOptions: string[];
  /** Each task's colour hue, the same the result rows' dots carry. */
  hues: ReadonlyMap<string, number>;
  onNavigate: (route: Route) => void;
};

/** The search results' view controls, all carried by the Add route. */
export function AddToolbar({
  query,
  sort,
  library,
  task,
  libraryOptions,
  taskOptions,
  hues,
  onNavigate,
}: AddToolbarProps) {
  return (
    <div className="library-toolbar">
      <Field
        className="control"
        inline
        label={t.add.filters.sort}
        control={(control) => (
          <Select
            {...control}
            value={sort}
            onChange={(event) => {
              onNavigate({
                name: "add",
                q: query,
                sort: event.currentTarget.value as SearchSort,
                library,
                task,
              });
            }}
          >
            <option value={DEFAULT_SEARCH_SORT}>{t.add.filters.relevance}</option>
            <option value="downloads">{t.add.filters.mostDownloads}</option>
            <option value="likes">{t.add.filters.mostLikes}</option>
            <option value="updated">{t.add.filters.recentlyUpdated}</option>
            <option value="created">{t.add.filters.newest}</option>
          </Select>
        )}
      />
      <Field
        className="control"
        inline
        label={t.add.filters.library}
        control={(control) => (
          <Select
            {...control}
            value={library}
            onChange={(event) => {
              onNavigate({
                name: "add",
                q: query,
                sort,
                library: event.currentTarget.value,
                task,
              });
            }}
          >
            <option value="">{t.add.filters.all}</option>
            {libraryOptions.map((option) => (
              <option key={option} value={option}>
                {option === NO_VALUE ? t.add.filters.none : option}
              </option>
            ))}
          </Select>
        )}
      />
      <Field
        className="control"
        inline
        label={t.add.filters.task}
        control={(control) => (
          <Select
            {...control}
            value={task}
            onChange={(event) => {
              onNavigate({
                name: "add",
                q: query,
                sort,
                library,
                task: event.currentTarget.value,
              });
            }}
          >
            <option value="">{t.add.filters.all}</option>
            {taskOptions.map((option) => (
              <option
                key={option}
                value={option}
                className={option === NO_VALUE ? undefined : "task-option"}
                style={option === NO_VALUE ? undefined : taskHueStyle(hues.get(option))}
              >
                {option === NO_VALUE ? t.add.filters.none : option}
              </option>
            ))}
          </Select>
        )}
      />
    </div>
  );
}
