import { NavLink } from "react-router";
import rcNumLogo from "../assets/images/withoutText.jpg";

export default function Header() {
  return (
    <header>
      <div className="header-container">
        <NavLink to="/" className="logo" aria-label="Assistant RCnum">
          <img src={rcNumLogo} alt="" />
        </NavLink>
        <nav>
          <a href="https://www.unige.ch/registresconseilge/" target="_blank" rel="noreferrer">
            Le projet RCnum
          </a>
        </nav>
      </div>
    </header>
  );
}
