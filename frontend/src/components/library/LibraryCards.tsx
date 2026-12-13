import type { ModelCard } from "../../api/endpoints";
import { t } from "../../i18n";
import type { Route } from "../../navigation";
import { ModelCardItem } from "./ModelCardItem";

type LibraryCardsProps = {
  models: ModelCard[];
  onOpen: (dirName: string) => void;
  onNavigate: (route: Route) => void;
  onChanged: () => void;
};

/** One stacked card per model, shown below 800px by the stylesheet. */
export function LibraryCards({ models, onOpen, onNavigate, onChanged }: LibraryCardsProps) {
  return (
    <ul className="model-cards" aria-label={t.library.table.caption}>
      {models.map((model) => (
        <ModelCardItem
          key={model.dir_name}
          model={model}
          onOpen={onOpen}
          onNavigate={onNavigate}
          onChanged={onChanged}
        />
      ))}
    </ul>
  );
}
