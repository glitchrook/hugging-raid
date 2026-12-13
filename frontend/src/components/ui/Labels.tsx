import { Badge } from "./Badge";
import { t } from "../../i18n";
import type { ReactNode } from "react";

type LabelsProps = {
  title: string;
  values: string[] | null | undefined;
  children?: ReactNode;
};

/** Labels with one visible "unknown" placeholder for an empty list. */
export function Labels({ title, values, children }: LabelsProps) {
  const shown = values?.filter((value) => value !== "") ?? [];
  return (
    <div className="field">
      <dt>{title}</dt>
      <dd className={children === undefined ? undefined : "field-value"}>
        {shown.length === 0 ? (
          <Badge variant="neutral">{t.states.unknown}</Badge>
        ) : (
          shown.map((value) => (
            <Badge key={value} variant="neutral">
              {value}
            </Badge>
          ))
        )}
        {children}
      </dd>
    </div>
  );
}
