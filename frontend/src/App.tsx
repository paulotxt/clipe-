import { useEffect, useRef, useState } from "react";
import { useApi, type Backup, type Schedule } from "./api";
import { Accounts, Preferences } from "./pages/Accounts";
import { Calendar, late } from "./pages/Calendar";
import { Home } from "./pages/Home";
import { NewProject } from "./pages/NewProject";
import { Performance } from "./pages/Performance";
import { ProjectPage } from "./pages/Project";
import { Publish } from "./pages/Publish";
import { Ready } from "./pages/Ready";
import { Review } from "./pages/Review";
import { TikTok } from "./pages/TikTok";
import { Fault } from "./ui";
import { useZoom } from "./zoom";

const MENU = [["#/", "Início"], ["#/novo", "Novo projeto"], ["#/publicacoes", "Publicações"],
  ["#/cronograma", "Cronograma"], ["#/desempenho", "Desempenho"],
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
  const zoom = useZoom();
  const health = useApi<{ worker_on: boolean }>("/health", 5000);
  const due = useApi<Schedule>("/schedule", 60000).data?.items.filter(late).length ?? 0;
  const copyError = useApi<Backup>("/backup", 60000).data?.second?.error ?? "";
  const on = health.data?.worker_on ?? true;
  const [, page, id] = route.split("/");
  return <div className="mx-auto min-h-dvh max-w-6xl px-5 pb-16">
    <header className="flex flex-wrap items-center gap-x-8 gap-y-2 py-5">
      <a href="#/" className="text-xl font-bold tracking-tight">Clipper</a>
      <nav aria-label="Principal" className="flex flex-wrap gap-x-5 gap-y-1">
        {MENU.map(([to, name]) => <a key={to} href={to} aria-current={route === to ? "page" : undefined}
          className="py-1 text-soft hover:text-ink aria-[current]:text-accent">{name}
          {to === "#/cronograma" && due > 0 && <span className="ml-1.5 rounded-full bg-warn px-2 text-sm font-semibold text-black">{due}<span className="sr-only"> na hora de postar</span></span>}</a>)}
      </nav>
    </header>
    <main key={route} className="space-y-6">
      <Fault text={health.error} />
      {copyError && page !== "configuracoes" && <p role="status" className="rounded-lg border border-warn/50 px-4 py-3 text-warn">{copyError}</p>}
      {page === "novo" ? <NewProject />
        : page === "projeto" && id ? <ProjectPage id={id} workerOn={on} />
        : page === "corte" && id ? <Review id={id} workerOn={on} />
        : page === "publicacoes" ? <Ready />
        : page === "cronograma" ? <Calendar />
        : page === "publicar" && id ? <Publish id={id} />
        : page === "tiktok" && id ? <TikTok id={id} />
        : page === "desempenho" ? <Performance />
        : page === "contas" ? <Accounts />
        : page === "configuracoes" ? <Preferences workerOn={on} />
        : <Home />}
    </main>
    <p role="status" className={zoom === null ? "sr-only" : "fixed top-4 right-4 z-10 rounded-lg border border-line bg-panel px-4 py-2 shadow-xl shadow-black/50"}>
      {zoom !== null && `Zoom ${Math.round(zoom * 100)}%. Ctrl+0 volta ao normal.`}</p>
  </div>;
}
