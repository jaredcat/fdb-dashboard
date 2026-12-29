import { api } from "../lib/api";
import { available, languageName, setLocale, t, useLocale } from "../lib/i18n";

export function LanguageSelect({
  person,
  saved,
}: Readonly<{ person?: string; saved?: () => Promise<void> }>) {
  const locale = useLocale();
  const languages = available();
  return (
    <label className="language-select">
      <span className="sr-only">{t("language.label")}</span>
      <select
        aria-label={t("language.label")}
        value={locale}
        onChange={(event) => {
          const next = event.target.value;
          setLocale(next);
          if (person) {
            void api(`/api/people/${encodeURIComponent(person)}/language`, {
              language: next,
            })
              .then(() => saved?.())
              .catch(() => {
                // The UI language still applies if the person preference cannot be saved.
              });
          } else {
            void saved?.();
          }
        }}
      >
        {languages.map((code) => (
          <option key={code} value={code}>
            {languageName(code)}
          </option>
        ))}
      </select>
    </label>
  );
}
