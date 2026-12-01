import { createBrowserRouter, redirect } from "react-router";
import AppLayout from "./layouts/AppLayout";
import Chat from "./pages/Chat";
import NotFound from "./pages/NotFound";

const router = createBrowserRouter(
  [
    {
      path: "/",
      Component: AppLayout,
      children: [
        { index: true, Component: Chat }, // the assistant is the landing page
        // links shared before the assistant moved to "/", question links (?q=...) included
        { path: "chat", loader: ({ request }) => redirect(`/${new URL(request.url).search}`) },
        { path: "*", Component: NotFound },
      ],
    },
  ],
  { basename: import.meta.env.VITE_BASENAME || "/" },
);

export default router;
