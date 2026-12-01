import { NavLink } from "react-router";
import rcNumLogo from "../assets/images/withoutText.jpg";
import { useI18n, type Lang } from "../i18n";

const LANGS: { code: Lang; label: string; name: string }[] = [
  { code: "fr", label: "FR", name: "Français" },
  { code: "en", label: "EN", name: "English" },
];

export default function Header() {
  const { lang, setLang, t } = useI18n();
  return (
    <header>
      <div className="header-container">
        <NavLink to="/" className="logo" aria-label={t("header.logo")}>
          <img src={rcNumLogo} alt="" />
        </NavLink>
        <nav>
          <a href="https://www.unige.ch/registresconseilge/" target="_blank" rel="noreferrer">
            {t("header.project")}
          </a>
          <div className="lang-switch" role="group" aria-label={t("header.language")}>
            {LANGS.map((l) => (
              <button
                key={l.code}
                type="button"
                lang={l.code}
                title={l.name}
                aria-pressed={lang === l.code}
                className={lang === l.code ? "active" : ""}
                onClick={() => setLang(l.code)}
              >
                {l.label}
              </button>
            ))}
          </div>
        </nav>
      </div>
    </header>
  );
}
