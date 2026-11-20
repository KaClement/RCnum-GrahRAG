import { createBrowserRouter } from "react-router";
import AppLayout from "./layouts/AppLayout";
import Chat from "./pages/Chat";
import Home from "./pages/Home";
import NotFound from "./pages/NotFound";

const router = createBrowserRouter(
  [
    {
      path: "/",
      Component: AppLayout,
      children: [
        { index: true, Component: Home },
        { path: "chat", Component: Chat },
        { path: "*", Component: NotFound },
      ],
    },
  ],
  { basename: import.meta.env.VITE_BASENAME || "/" },
);

export default router;
