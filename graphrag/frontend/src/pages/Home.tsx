import { NavLink } from "react-router";
import objetThumbnail from "../assets/images/objetThumbnail_2_1.jpg";
import rcNumLogo from "../assets/images/withoutText.jpg";
import styles from "./Home.module.css";

export default function Home() {
  return (
    <>
      <div className={`${styles.block} ${styles.head}`}>
        <div className={`${styles.column} ${styles.left}`}>
          <img src={rcNumLogo} alt="Logo du projet RCnum" className={styles.logo} />
        </div>
        <div className={`${styles.column} ${styles.right} ms-3`}>
          <h1 className={styles.mainTitle}>RCnum</h1>
          <p className={styles.subtitle}>
            Une édition sémantique et multilingue en ligne des registres du Conseil de Genève (1545-1550)
          </p>
        </div>
      </div>

      <div className={`${styles.block} bg-secondary-25`}>
        <div className="container pt-5 pb-5">
          <p className="lead">
            Découvrez sur cette plateforme les Registres du Conseil (RC) de Genève à l’époque de Calvin, une source
            indispensable pour l’histoire politique, juridique, économique, sociale et religieuse de la cité à une
            époque décisive de son existence.
          </p>
          <p className="mt-3">
            Plus d'informations sur le projet RCnum sur le{" "}
            <a href="https://www.unige.ch/registresconseilge/" target="_blank" rel="noreferrer">
              site du projet
            </a>
            .
          </p>
        </div>
      </div>

      <div className={styles.block}>
        <div className={`${styles.column} ${styles.half} ps-5 pe-5`}>
          <h2>Assistant IA</h2>
          <p className="text-muted">
            Posez vos questions en langage naturel : l'assistant cherche dans les registres, lit les procès-verbaux
            et répond en citant le registre, le folio et la date de chaque information.
          </p>
          <NavLink to="/chat">Essayer l'assistant</NavLink>
        </div>
        <div className={`${styles.column} ${styles.half}`}>
          <img src={objetThumbnail} alt="" width="100%" />
        </div>
      </div>
    </>
  );
}
