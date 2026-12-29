import { useEffect, useRef, useState } from "react";
import { useApi } from "./api";
import { Accounts, Preferences } from "./pages/Accounts";
import { Home } from "./pages/Home";
import { NewProject } from "./pages/NewProject";
import { Performance } from "./pages/Performance";
import { ProjectPage } from "./pages/Project";
import { Publish } from "./pages/Publish";
import { Ready } from "./pages/Ready";
import { Review } from "./pages/Review";
import { TikTok } from "./pages/TikTok";
import { Fault } from "./ui";

const MENU = [["#/", "Início"], ["#/novo", "Novo projeto"], ["#/publicacoes", "Publicações"],
  ["#/desempenho", "Desempenho"],
  ["#/contas", "Contas"], ["#/configuracoes", "Configurações"]] as const;

/** Mudança ainda não salva na tela atual. A revisão liga e desliga. */
export const unsaved = { on: false };
const QUESTION = "Há mudanças não salvas neste corte. Sair sem salvar?";

function useRoute() {
  const [route, setRoute] = useState(location.hash || "#/");
  const current = useRef(route);
  useEffect(() => {
    const change = () => {
      const next = location.hash || "#/";
      if (next === current.current) return;
      if (unsaved.on && !confirm(QUESTION)) return history.replaceState(null, "", current.current);
      unsaved.on = false;
      current.current = next;
      setRoute(next);
      scrollTo(0, 0);
    };
    const leave = (event: BeforeUnloadEvent) => { if (unsaved.on) event.preventDefault(); };
    addEventListener("hashchange", change);
    addEventListener("beforeunload", leave);
    return () => { removeEventListener("hashchange", change); removeEventListener("beforeunload", leave); };
  }, []);
  return route;
}

export function App() {
  const route = useRoute();
  const health = useApi<{ worker_on: boolean }>("/health", 5000);
  const on = health.data?.worker_on ?? true;
  const [, page, id] = route.split("/");
  return <div className="mx-auto min-h-dvh max-w-6xl px-5 pb-16">
    <header className="flex flex-wrap items-center gap-x-8 gap-y-2 py-5">
      <a href="#/" className="text-xl font-bold tracking-tight">Clipper</a>
      <nav aria-label="Principal" className="flex flex-wrap gap-x-5 gap-y-1">
        {MENU.map(([to, name]) => <a key={to} href={to} aria-current={route === to ? "page" : undefined}
          className="py-1 text-soft hover:text-ink aria-[current]:text-accent">{name}</a>)}
      </nav>
    </header>
    <main key={route} className="space-y-6">
      <Fault text={health.error} />
      {page === "novo" ? <NewProject />
        : page === "projeto" && id ? <ProjectPage id={id} workerOn={on} />
        : page === "corte" && id ? <Review id={id} workerOn={on} />
        : page === "publicacoes" ? <Ready />
        : page === "publicar" && id ? <Publish id={id} />
        : page === "tiktok" && id ? <TikTok id={id} />
        : page === "desempenho" ? <Performance />
        : page === "contas" ? <Accounts />
        : page === "configuracoes" ? <Preferences workerOn={on} />
        : <Home />}
    </main>
  </div>;
}
