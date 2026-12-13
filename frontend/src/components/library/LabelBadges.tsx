import { t } from "../../i18n";
import { Badge } from "../ui/Badge";
import { labelValues } from "./modelView";

type LabelBadgesProps = {
  values: string[] | null | undefined;
};

/** One neutral badge per data value, with one placeholder when there is none. */
export function LabelBadges({ values }: LabelBadgesProps) {
  const shown = labelValues(values);
  return (
    <span className="label-badges">
      {shown.map((value) => (
        <Badge key={value === t.states.unknown ? "unknown" : value} variant="neutral">
          {value}
        </Badge>
      ))}
    </span>
  );
}
