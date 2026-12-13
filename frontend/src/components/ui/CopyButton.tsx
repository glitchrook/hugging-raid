import { useState } from "react";
import { t } from "../../i18n";
import { IconButton } from "./IconButton";
import { CheckIcon, CopyIcon } from "./icons";

type CopyButtonProps = {
  value: string;
  label: string;
};

/** Copy a value and say so, without ever putting the value in the label. */
export function CopyButton({ value, label }: CopyButtonProps) {
  const [copied, setCopied] = useState(false);
  return (
    <IconButton
      icon={copied ? <CheckIcon /> : <CopyIcon />}
      label={copied ? t.states.copied : t.states.copy(label)}
      size="sm"
      className="copy-button"
      onClick={() => {
        void navigator.clipboard.writeText(value).then(
          () => {
            setCopied(true);
          },
          () => {
            setCopied(false);
          },
        );
      }}
    />
  );
}
