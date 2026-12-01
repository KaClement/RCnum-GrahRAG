import { NavLink } from "react-router";
import { useI18n } from "../i18n";

export default function NotFound() {
  const { t } = useI18n();
  return (
    <div className="container text-center mt-5">
      <h1>{t("notFound.title")}</h1>
      <NavLink to="/">{t("notFound.back")}</NavLink>
    </div>
  );
}
