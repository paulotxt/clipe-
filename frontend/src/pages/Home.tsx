import { active, clock, useApi, type Project } from "../api";
import { Empty, Fault, Loading } from "../ui";

function summary({ job, clips }: Project): [string, string] {
  if (active(job)) return [`${job!.message ?? "Processando"} (${Math.round(job!.progress * 100)}%)`, "text-accent"];
  if (job?.status === "failed") return ["Parou: precisa de você", "text-bad"];
  if (!clips.total) return [job?.status === "cancelled" ? "Cancelado" : "Só transcrito", "text-soft"];
  const review = clips.ready + clips.draft;
  if (review) return [`${review} para revisar`, "text-warn"];
  if (clips.approved) return [`${clips.approved} sem vídeo final`, "text-warn"];
  return [clips.exported ? `${clips.exported} prontos para postar` : "Todos rejeitados", "text-good"];
}

export function Home() {
  const { data, error } = useApi<Project[]>("/projects", (all) => (all.some((p) => active(p.job)) ? 2000 : 0));
  return <>
    <div className="flex flex-wrap items-center justify-between gap-4">
      <h1 className="text-2xl font-bold">Seus projetos</h1>
      <a href="#/novo" className="rounded-lg bg-accent px-4 py-2 font-semibold text-black hover:brightness-110">Novo projeto</a>
    </div>
    <Fault text={error} />
    {!data ? !error && <Loading />
      : !data.length ? <Empty>Nenhum projeto ainda. Comece com um vídeo longo do seu computador.</Empty>
      : <ul className="divide-y divide-line rounded-xl border border-line bg-panel">
        {data.map((project) => {
          const [text, color] = summary(project);
          return <li key={project.id}>
            <a href={`#/projeto/${project.id}`} className="flex flex-wrap items-center justify-between gap-x-6 gap-y-1 px-5 py-4 hover:bg-line/40">
              <span className="min-w-0"><span className="block truncate font-semibold">{project.name}</span>
                <span className="text-sm text-soft">
                  {new Date(project.created_at).toLocaleDateString("pt-BR")}
                  {project.duration != null && `, ${clock(project.duration)} de vídeo`}
                  {project.clips.total > 0 && `, ${project.clips.total} cortes`}</span></span>
              <span className={color}>{text}</span>
            </a>
          </li>;
        })}
      </ul>}
  </>;
}
