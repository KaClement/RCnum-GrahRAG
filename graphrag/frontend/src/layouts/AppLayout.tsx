import { Outlet, useLocation } from "react-router";
import "./AppLayout.css";
import Footer from "./Footer";
import Header from "./Header";

export default function AppLayout() {
  const isChat = useLocation().pathname === "/"; // the assistant is the landing page
  return (
    <>
      <Header />
      <main className={isChat ? "chat-main" : ""}>
        <Outlet />
      </main>
      {!isChat && <Footer />}
    </>
  );
}
