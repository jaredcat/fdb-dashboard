import { t } from "../lib/i18n";
import type { FormHelp as Help, RequestItem } from "../lib/types";
import { CopyButton, External, keyed, LinkedText } from "./shared";
import { checkFormCommand, type Command } from "./tools";

export function FormHelp({
  request,
  help,
}: Readonly<{ request: RequestItem; help: Help }>) {
  return (
    <div className="form-help">
      {help.guidance.map((text) => (
        <p key={text}>
          <LinkedText text={text} />
        </p>
      ))}
      {help.source && (
        <p>
          <External href={help.source}>{t("form.instructions")}</External>
        </p>
      )}
      {request.form_note && (
        <p className="muted">
          <strong>{t("form.asks")} </strong>
          {request.form_note}
        </p>
      )}
      {help.fields.length > 0 && (
        <>
          <p className="muted">
            {t("form.check_page")}
            {request.commands.noid && t("form.id_help")}
          </p>
          <div className="buttons copy-fields">
            {keyed(help.fields, (field) => [field.label, field.value]).map(
              ({ item: field, key }) => (
                <CopyButton key={key} text={field.value} label={field.label} />
              ),
            )}
          </div>
        </>
      )}
    </div>
  );
}

export function CheckFormButton({
  request,
  demo,
  run,
}: Readonly<{
  request: RequestItem;
  demo: boolean;
  run: (command: Command) => void;
}>) {
  return (
    <button
      type="button"
      disabled={demo}
      title={demo ? t("form.demo") : undefined}
      onClick={() => {
        run(checkFormCommand(request));
      }}
    >
      {t("tools.check_form")}
    </button>
  );
}
