import { useId } from "react";
import { formatBytes, formatDateTime, formatInteger, t } from "../../i18n";
import type { ModelDetail } from "../../api/endpoints";
import { Badge } from "../ui/Badge";
import { IconButton } from "../ui/IconButton";
import { Labels } from "../ui/Labels";
import { EditIcon, RefreshIcon } from "../ui/icons";
import { EditFieldForm } from "./EditFieldForm";
import type { EditableField, EditFieldController } from "./useEditField";

const fieldLabels: Record<EditableField, string> = {
  format: t.detail.format,
  quantization: t.detail.quantization,
  runtime: t.detail.runtime,
  license: t.detail.license,
  parameter_count: t.detail.parameters,
  tags: t.detail.tags,
};

/** Block 1: the local archive's revision, size, archive date and latest update. */
export function LocalBlock({ detail }: { detail: ModelDetail }) {
  const headingId = useId();
  const revision = detail.revision ?? null;

  return (
    <section className="detail-block" aria-labelledby={headingId}>
      <div className="detail-block-heading">
        <h3 id={headingId}>{t.detail.localTitle}</h3>
      </div>
      <dl className="detail-grid">
        <div className="field">
          <dt>{t.detail.fullRevision}</dt>
          <dd className="mono" title={revision ?? undefined}>
            {revision === null ? t.states.unknown : t.states.shortRevision(revision)}
          </dd>
        </div>
        <div className="field">
          <dt>{t.detail.size}</dt>
          <dd>{detail.total_size == null ? t.states.unknown : formatBytes(detail.total_size)}</dd>
        </div>
        <div className="field">
          <dt>{t.detail.archived}</dt>
          <dd>{formatDateTime(detail.archived_at)}</dd>
        </div>
        <div className="field">
          <dt>{t.detail.latestUpdate}</dt>
          <dd>
            {detail.updated_at == null ? t.detail.neverUpdated : formatDateTime(detail.updated_at)}
          </dd>
        </div>
      </dl>
    </section>
  );
}

/** Block 3: parameters, format, quantization and license, each editable inline. */
export function InfoBlock({ detail, edit }: { detail: ModelDetail; edit: EditFieldController }) {
  const headingId = useId();
  const listFields = ["format", "quantization"] as const;

  return (
    <section className="detail-block" aria-labelledby={headingId}>
      <div className="detail-block-heading">
        <h3 id={headingId}>{t.detail.infoTitle}</h3>
      </div>
      <dl className="detail-grid">
        {edit.activeField === "parameter_count" ? (
          <div className="field wide">
            <EditFieldForm
              field="parameter_count"
              label={fieldLabels.parameter_count}
              initialText={initialText(detail, "parameter_count")}
              saving={edit.saving}
              error={edit.error}
              onSave={(value) => edit.save("parameter_count", value)}
              onCancel={edit.cancel}
            />
          </div>
        ) : (
          <div className="field">
            <dt>{fieldLabels.parameter_count}</dt>
            <dd className="field-value">
              <span>{formatInteger(detail.parameter_count ?? Number.NaN, "compact")}</span>
              <EditControls detail={detail} field="parameter_count" edit={edit} />
            </dd>
          </div>
        )}
        {listFields.map((field) =>
          edit.activeField === field ? (
            <div key={field} className="field wide">
              <EditFieldForm
                field={field}
                label={fieldLabels[field]}
                initialText={initialText(detail, field)}
                saving={edit.saving}
                error={edit.error}
                onSave={(value) => edit.save(field, value)}
                onCancel={edit.cancel}
              />
            </div>
          ) : (
            <Labels key={field} title={fieldLabels[field]} values={detail[field]}>
              <EditControls detail={detail} field={field} edit={edit} />
            </Labels>
          ),
        )}
        {edit.activeField === "license" ? (
          <div className="field wide">
            <EditFieldForm
              field="license"
              label={fieldLabels.license}
              initialText={detail.license ?? ""}
              saving={edit.saving}
              error={edit.error}
              onSave={(value) => edit.save("license", value)}
              onCancel={edit.cancel}
            />
          </div>
        ) : (
          <div className="field">
            <dt>{fieldLabels.license}</dt>
            <dd className="field-value">
              <span>{detail.license ?? t.states.unknown}</span>
              <EditControls detail={detail} field="license" edit={edit} />
            </dd>
          </div>
        )}
      </dl>
    </section>
  );
}

/** Block 4: all tags as pills, with the edit control on the block header. */
export function TagsBlock({ detail, edit }: { detail: ModelDetail; edit: EditFieldController }) {
  const headingId = useId();
  const tags = detail.tags?.filter((tag) => tag !== "") ?? [];

  return (
    <section className="detail-block" aria-labelledby={headingId}>
      <div className="detail-block-heading">
        <h3 id={headingId}>{t.detail.tagsTitle}</h3>
        {edit.activeField !== "tags" && (
          <div className="detail-block-actions">
            <EditControls detail={detail} field="tags" edit={edit} />
          </div>
        )}
      </div>
      {edit.activeField === "tags" ? (
        <EditFieldForm
          field="tags"
          label={fieldLabels.tags}
          initialText={detail.tags?.join(", ") ?? ""}
          saving={edit.saving}
          error={edit.error}
          onSave={(value) => edit.save("tags", value)}
          onCancel={edit.cancel}
        />
      ) : (
        <div className="hub-tags">
          {tags.length === 0 ? (
            <span className="muted">{t.states.unknown}</span>
          ) : (
            tags.map((tag) => (
              <span key={tag} className="hub-tag hub-tag--neutral">
                {tag}
              </span>
            ))
          )}
        </div>
      )}
    </section>
  );
}

function EditControls({
  detail,
  field,
  edit,
}: {
  detail: ModelDetail;
  field: EditableField;
  edit: EditFieldController;
}) {
  const edited = detail.edited_fields?.includes(field) === true;
  const label = fieldLabels[field];

  return (
    <span className="field-controls">
      {edited && <Badge variant="neutral">{t.detail.edit.edited}</Badge>}
      {edited && (
        <IconButton
          icon={<RefreshIcon />}
          label={t.detail.edit.reset(label)}
          variant="ghost"
          size="sm"
          disabled={edit.saving}
          onClick={() => edit.reset(field)}
        />
      )}
      <IconButton
        icon={<EditIcon />}
        label={t.detail.edit.edit(label)}
        variant="ghost"
        size="sm"
        disabled={edit.saving}
        onClick={() => edit.open(field)}
      />
    </span>
  );
}

function initialText(detail: ModelDetail, field: EditableField): string {
  if (field === "license") {
    return detail.license ?? "";
  }
  if (field === "parameter_count") {
    return detail.parameter_count == null ? "" : String(detail.parameter_count / 1_000_000_000);
  }
  return detail[field]?.join(", ") ?? "";
}
