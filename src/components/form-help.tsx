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
          <External href={help.source}>Provider instructions ↗</External>
        </p>
      )}
      {request.form_note && (
        <p className="muted">
          <strong>What it asks: </strong>
          {request.form_note}
        </p>
      )}
      {help.fields.length > 0 && (
        <>
          <p className="muted">
            Check that the page takes privacy requests. Avoid signup and trial
            forms, and give only what is needed.
            {request.commands.noid &&
              " If it demands a photo of your ID, close it and choose Form demands ID under View details."}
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
      title={demo ? "The demo doesn't read broker forms." : undefined}
      onClick={() => {
        run(checkFormCommand(request));
      }}
    >
      What will it ask?
    </button>
  );
}
