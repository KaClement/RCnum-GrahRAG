import { NavLink } from "react-router";

export default function NotFound() {
  return (
    <div className="container text-center mt-5">
      <h1>Page introuvable</h1>
      <NavLink to="/">Retour à l'accueil</NavLink>
    </div>
  );
}
