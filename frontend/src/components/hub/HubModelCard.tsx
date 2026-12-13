import type { PreparedModel } from "./useHubModel";
import { t } from "../../i18n";

type HubModelCardProps = {
  model: PreparedModel;
};

/** The model card's descriptive facts, with every empty group omitted. */
export function HubModelCard({ model }: HubModelCardProps) {
  const groups = cardGroups(model);
  if (groups.length === 0) {
    return null;
  }

  return (
    <section className="hub-card">
      <h3>{t.hub.cardTitle}</h3>
      <dl className="detail-fields">
        {groups.map(([label, values]) => (
          <div className="field" key={label}>
            <dt>{label}</dt>
            <dd className="field-value">{values.join(", ")}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function cardGroups(model: PreparedModel): Array<[string, string[]]> {
  return (
    [
      [t.hub.cardLicense, model.card?.license],
      [t.hub.cardLanguages, model.card?.languages],
      [t.hub.cardDatasets, model.card?.datasets],
      [t.hub.cardBaseModel, model.card?.base_model],
    ] as const
  )
    .map(([label, values]) => [label, (values ?? []).filter((value) => value !== "")] as const)
    .filter(([, values]) => values.length > 0)
    .map(([label, values]) => [label, [...values]]);
}
