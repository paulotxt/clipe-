import { useEffect, useState } from "react";
import { active, call, clock, money, useAction, useApi, type Clip, type Project, type Settings } from "../api";
import { Badge, Button, Empty, Estimate, Fault, FIELD, Loading, Plays, Progress } from "../ui";
import { MODELS } from "./NewProject";

// Retomar repete o mesmo teto; aqui dá para aumentar.
const BUDGET = ["over_budget", "budget_reached"];

export function ProjectPage({ id, workerOn }: { id: string; workerOn: boolean }) {
  const project = useApi<Project>(`/projects/${id}`, (p) => (active(p.job) ? 1500 : 0));
  const running = active(project.data?.job);
  const clips = useApi<Clip[]>(`/projects/${id}/clips`, running ? 4000 : 0);
  const jobId = project.data?.job?.id;
  // O fim da tarefa pode ter criado outra (prévias) e sempre muda os cortes.
  useEffect(() => { void clips.reload(); if (!running) void project.reload(); }, [running, jobId]);
  const { busy, error, run } = useAction();
  const refresh = async () => { await project.reload(); await clips.reload(); };
  if (!project.data || !clips.data) {
    const fault = project.error || clips.error;
    return fault ? <Fault text={fault} /> : <Loading />;
  }
  const { name, job, rights } = project.data;
  const all = clips.data;
  const outdated = all.filter((c) => c.preview_outdated && c.status !== "rejected").length;
  const approved = all.filter((c) => c.status === "approved").length;
  const start = (what: string) => run(async () => { await call("POST", `/projects/${id}/${what}`); await refresh(); });
  return <>
    <div>
      <h1 className="text-2xl font-bold break-words">{name}</h1>
      <p className="mt-1 text-sm text-soft">Direitos: {rights.text}{rights.note && ` Registro: ${rights.note}`}</p>
    </div>
    <Fault text={project.error} />
    {job && <Progress job={job} workerOn={workerOn} after={refresh} />}
    <Fault text={error} />
    {!running && (outdated > 0 || approved > 0) && <div className="flex flex-wrap gap-3">
      {approved > 0 && <Button look="main" disabled={busy} onClick={() => start("export")}>
        Gerar vídeo final dos aprovados ({approved})</Button>}
      {outdated > 0 && <Button disabled={busy} onClick={() => start("previews")}>Atualizar prévias ({outdated})</Button>}
    </div>}
    {all.length > 0
      ? <ul className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">{all.map((clip) => <Card key={clip.id} clip={clip} />)}</ul>
      : !running && job?.status === "done" && <Empty>{job.kind === "select" ? job.message : "Este vídeo só foi transcrito. Escolha os cortes abaixo."}</Empty>}
    {!running && (job?.status !== "failed" || BUDGET.includes(job.error_code ?? "")) && <Again id={id} replacing={all.length > 0} after={refresh} />}
    {!running && <Remove id={id} name={name} downloaded={project.data.source_kind === "url"} />}
  </>;
}

function Remove({ id, name, downloaded }: { id: string; name: string; downloaded: boolean }) {
  const { busy, error, run } = useAction();
  return <div className="space-y-3">
    <Button look="danger" disabled={busy} onClick={() => {
      if (!confirm(`Apagar de vez o projeto “${name}”?\n\nSaem os cortes, as prévias, os vídeos finais e a transcrição${downloaded ? ", e também o vídeo que o Clipper baixou do link" : ""}. Não vai para a Lixeira.\n\nFicam ${downloaded ? "" : "o seu vídeo original, "}o histórico de envios e os números de desempenho.`)) return;
      void run(async () => { await call("DELETE", `/projects/${id}`); location.hash = "#/"; });
    }}>Apagar projeto</Button>
    <Fault text={error} />
  </div>;
}

function Card({ clip }: { clip: Clip }) {
  const { version } = clip;
  return <li className={`flex flex-col overflow-hidden rounded-xl border border-line bg-panel ${clip.status === "rejected" ? "opacity-70" : ""}`}>
    {version?.preview_url
      ? <video src={version.preview_url} controls preload="metadata" aria-label={`Prévia do corte ${clip.position}`} className="aspect-9/16 max-h-112 w-full bg-black" />
      : <div className="grid aspect-9/16 max-h-112 w-full place-items-center bg-black text-soft">Prévia ainda não gerada</div>}
    <div className="flex grow flex-col gap-3 p-4">
      <div className="flex items-center justify-between gap-2"><Badge clip={clip} />
        <span className="text-sm text-soft">{clock(version?.seconds ?? clip.end - clip.start)}</span></div>
      <h2 className="font-semibold">{clip.position}. {clip.title}</h2>
      <p className="text-sm text-soft">{clip.reason}</p>
      <p className="text-sm" title={clip.platform.why}>Sugestão: {clip.platform.name}</p>
      <a href={`#/corte/${clip.id}`} aria-label={`Revisar corte ${clip.position}`}
        className="mt-auto rounded-lg border border-control px-4 py-2 text-center font-semibold hover:bg-line">
        {clip.status === "exported" ? "Abrir" : "Revisar"}</a>
    </div>
  </li>;
}

function Again({ id, replacing, after }: { id: string; replacing: boolean; after: () => void }) {
  const settings = useApi<Settings>("/settings");
  const [model, setModel] = useState("");
  const [plays, setPlays] = useState(false);
  const [budget, setBudget] = useState("");
  const { busy, error, run } = useAction();
  if (!settings.data) return null;
  const value = model || settings.data.ai_model;
  const limit = budget || money(settings.data.ai_budget_usd);
  return <details open={!replacing} className="rounded-xl border border-line bg-panel p-5">
    <summary className="cursor-pointer font-semibold">{replacing ? "Escolher os cortes de novo" : "Escolher os cortes"}</summary>
    <div className="mt-4 space-y-4">
      {replacing && <p className="text-sm text-soft">A lista acima é trocada pela nova. Os vídeos já gerados continuam na pasta, e os
        finais aprovados continuam em Publicações. Com o mesmo modelo, a resposta guardada é reaproveitada.</p>}
      <label className="block max-w-xs">Modelo da IA
        <select value={value} onChange={(e) => setModel(e.target.value)} className={`${FIELD} mt-1`}>
          {settings.data.ai_models.map((m) => <option key={m} value={m}>{MODELS[m] ?? m}</option>)}
        </select></label>
      <Plays value={plays} onChange={setPlays} />
      <label className="block max-w-xs">Teto de uso, em US$
        <input inputMode="decimal" value={limit} onChange={(e) => setBudget(e.target.value)} className={`${FIELD} mt-1`} /></label>
      <p className="text-sm text-soft">O valor é o equivalente em preço de API, não uma cobrança. <Estimate /></p>
      <Fault text={error} />
      <Button disabled={busy} onClick={() => {
        if (replacing && !confirm("Trocar a lista de cortes deste projeto por uma nova?")) return;
        void run(async () => { await call("POST", `/projects/${id}/selection`, { model: value, plays, budget_usd: Number(limit.replace(",", ".")) }); after(); });
      }}>Escolher agora</Button>
    </div>
  </details>;
}

