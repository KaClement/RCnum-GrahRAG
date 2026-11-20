import cuiLogo from "../assets/images/cui_q.png";
import egLogo from "../assets/images/eg.png";
import ftiLogo from "../assets/images/FTI.png";
import fnsLogo from "../assets/images/logo_snf_white_en.png";

export default function Footer() {
  return (
    <footer>
      <div className="footer-images">
        <img src={cuiLogo} alt="Logo du Centre Universitaire d'Informatique" />
        <img src={egLogo} alt="Logo de la Fondation de l'Encyclopédie de Genève" />
        <img src={ftiLogo} alt="Logo de la Faculté de traduction et d'interprétation" />
        <img src={fnsLogo} alt="Logo du Fonds national suisse" />
      </div>
      <p className="footer-privacy">
        Les questions posées à l'assistant sont transmises au service de langage Claude (Anthropic) pour produire
        la réponse. N'y indiquez pas de données personnelles.
      </p>
      <div>
        &copy; RCnum {new Date().getFullYear()} &mdash;{" "}
        <a href="https://www.unige.ch/registresconseilge/" target="_blank" rel="noreferrer">
          Site du projet
        </a>
      </div>
    </footer>
  );
}
