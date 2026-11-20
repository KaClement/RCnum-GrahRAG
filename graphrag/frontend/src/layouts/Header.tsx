import { NavLink } from "react-router";
import rcNumLogo from "../assets/images/withoutText.jpg";

export default function Header() {
  return (
    <header>
      <div className="header-container">
        <NavLink to="/" className="logo" aria-label="Accueil RCnum">
          <img src={rcNumLogo} alt="" />
        </NavLink>
        <nav>
          <NavLink to="/" end>
            Accueil
          </NavLink>
          <NavLink to="/chat">Assistant</NavLink>
        </nav>
      </div>
    </header>
  );
}
