import { useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import { call, money, useAction, useApi, type AiCheck, type Clip, type Job, type Status } from "./api";

const LOOKS = {
  main: "bg-accent text-black hover:brightness-110",
  plain: "border border-control hover:bg-line",
  danger: "border border-bad/60 text-bad hover:bg-bad/10",
};

export function Button({ look = "plain", className = "", ...rest }:
  ButtonHTMLAttributes<HTMLButtonElement> & { look?: keyof typeof LOOKS }) {
  return <button type="button" {...rest} className={`rounded-lg px-4 py-2 font-semibold
    transition disabled:opacity-45 ${LOOKS[look]} ${className}`} />;
}

export const FIELD = "w-full rounded-lg border border-control bg-base px-3 py-2 placeholder:text-soft";

export function Panel({ title, note, children }: { title?: string; note?: string; children: ReactNode }) {
  return <section className="rounded-xl border border-line bg-panel p-5">
    {title && <h2 className="text-lg font-semibold">{title}</h2>}
    {note && <p className="mt-1 text-sm text-soft">{note}</p>}
    <div className={title ? "mt-4" : ""}>{children}</div>
  </section>;
}

/** Painel recolhido, com o valor atual no título. */
export function Fold({ title, value, note, alert = false, onOpen, children }: {
  title: string; value: string; note?: string; alert?: boolean; onOpen?: () => void; children: ReactNode;
}) {
  return <details className="group rounded-xl border border-line bg-panel" onToggle={(e) => { if (e.currentTarget.open) onOpen?.(); }}>
    <summary className="flex cursor-pointer list-none items-baseline gap-x-4 rounded-xl p-5 hover:bg-line/40 [&::-webkit-details-marker]:hidden">
      <h2 className="shrink-0 text-lg font-semibold">{title}</h2>
      <span className={`min-w-0 flex-1 truncate text-right ${alert ? "text-bad" : "text-soft"}`}>{value}</span>
      <span aria-hidden="true" className="text-soft transition group-open:rotate-90">›</span>
    </summary>
    <div className="px-5 pb-5">
      {note && <p className="mb-4 text-sm text-soft">{note}</p>}
      {children}
    </div>
  </details>;
}

export const Fault = ({ text }: { text: string }) => text
  ? <p role="alert" className="rounded-lg border border-bad/50 bg-bad/10 px-4 py-3 text-bad">{text}</p>
  : null;
export const Loading = () => <p role="status" className="py-10 text-soft">Carregando…</p>;
export const Empty = ({ children }: { children: ReactNode }) =>
  <div className="rounded-xl border border-dashed border-control px-6 py-12 text-center text-soft">{children}</div>;

export const STATUS: Record<Status, [string, string]> = {
  draft: ["Prévia desatualizada", "text-warn border-warn/50"],
  ready: ["Para revisar", "text-accent border-accent/50"],
  approved: ["Aprovado", "text-good border-good/50"],
  exported: ["Vídeo final pronto", "text-good border-good/50"],
  rejected: ["Rejeitado", "text-soft border-control"],
};
export function Badge({ clip }: { clip: Clip }) {
  const [text, look] = STATUS[clip.status];
  return <span className={`inline-block whitespace-nowrap rounded-full border px-3 py-0.5 text-sm ${look}`}>{text}</span>;
}
export const Estimate = () =>
  <span className="rounded border border-control px-1.5 text-xs text-soft">estimativa</span>;

export function Copy({ text, label }: { text: string; label: string }) {
  const [said, setSaid] = useState("");
  return <Button onClick={async () => {
    try { await navigator.clipboard.writeText(text); setSaid("Copiado"); }
    catch { setSaid("Não consegui copiar"); }
    setTimeout(() => setSaid(""), 2000);
  }}><span aria-live="polite">{said || label}</span></Button>;
}

const KIND = { transcribe: "Transcrição", select: "Escolha dos cortes", render: "Geração dos vídeos" };

/** Andamento da tarefa, com cancelar e retomar. Tarefa concluída não aparece. */
export function Progress({ job, workerOn, after }: { job: Job; workerOn: boolean; after: () => void }) {
  const { busy, error, run } = useAction();
  if (job.status === "done") return null;
  const percent = Math.round(job.progress * 100);
  const stopped = job.status === "failed" || job.status === "cancelled";
  const act = (what: string) => run(async () => { await call("POST", `/jobs/${job.id}/${what}`); after(); });
  return <Panel title={stopped ? (job.status === "failed" ? "A tarefa parou" : "Tarefa cancelada") : KIND[job.kind]}>
    <div className="space-y-4">
      {stopped
        ? <Fault text={job.message ?? "Tarefa interrompida."} />
        : <>
          <div role="progressbar" aria-label={KIND[job.kind]} aria-valuenow={percent} aria-valuemin={0}
            aria-valuemax={100} className="h-2 overflow-hidden rounded-full bg-line">
            <div className="h-full bg-accent transition-[width]" style={{ width: `${percent}%` }} />
          </div>
          <p className="flex justify-between gap-4 text-soft"><span>{job.message}</span><span>{percent}%</span></p>
          {!workerOn && <Fault text="O processamento está desligado. Feche e abra o Clipper de novo." />}
          {job.ai?.estimate_usd != null && <p className="text-sm text-soft">Uso da IA: equivalente a US${" "}
            {money(job.ai.spent_usd_estimate)} de {money(job.ai.budget_usd)} <Estimate /></p>}
        </>}
      <Fault text={error} />
      {stopped
        ? <Button look="main" disabled={busy} onClick={() => act("retry")}>Retomar</Button>
        : <Button disabled={busy || job.cancel_requested} onClick={() => act("cancel")}>
          {job.cancel_requested ? "Cancelando…" : "Cancelar"}</Button>}
    </div>
  </Panel>;
}

/** Botões de rádio com cara de cartão. `picture`: endereço da amostra, sem a extensão. */
export function Choice<T extends string>({ name, legend, value, options, onChange, picture }: {
  name: string; legend: string; value: T; options: [T, string, string][]; onChange: (value: T) => void;
  picture?: (value: T) => string | null;
}) {
  return <fieldset>
    <legend className="mb-2 font-semibold">{legend}</legend>
    <div className="grid gap-2 sm:grid-cols-2">
      {options.map(([id, title, note]) =>
        <label key={id} className="flex gap-3 rounded-lg border border-line p-3 has-checked:border-accent has-checked:bg-accent/5">
          <input type="radio" name={name} checked={value === id} onChange={() => onChange(id)} className="mt-1 accent-accent" />
          <span><span className="block">{title}</span><span className="block text-sm text-soft">{note}</span>
            {picture?.(id) && <picture>
              <source srcSet={`${picture(id)}.png`} media="(prefers-reduced-motion: reduce)" />
              <img src={`${picture(id)}.webp`} alt="" width={400} height={180} loading="lazy" className="mt-2 w-full max-w-60 rounded" />
            </picture>}</span>
        </label>)}
    </div>
  </fieldset>;
}

export const STYLES: [Clip["style"], string, string][] = [
  ["impacto", "Impacto", "Uma palavra enorme por vez, que salta e troca de cor. Para jogos"],
  ["pulo", "Pulo", "A frase inteira, e a palavra falada cresce em verde-limão"],
  ["pilula", "Pílula", "Uma forma roxa desliza de palavra em palavra"],
  ["marcador", "Marca-texto", "Uma faixa amarela passa atrás da palavra forte"],
  ["editorial", "Editorial", "Letra elegante que ganha foco devagar. Para conversa e história"],
  ["cascata", "Cascata", "A palavra forte cresce em ciano"],
  ["limpo", "Limpo", "Branco, com a palavra forte em negrito"],
  ["destaque", "Destaque", "Maiúsculas, com a palavra falada em amarelo"],
  ["caixa", "Caixa", "Uma caixa verde acompanha a palavra falada"],
  ["karaoke", "Karaokê", "A frase aparece inteira e acende conforme a fala"],
  ["palavra", "Palavra", "Uma palavra grande por vez"],
  ["etiqueta", "Etiqueta", "Faixa escura atrás da frase; lê bem sobre jogo"],
  ["neon", "Neon", "Brilho rosa, com a palavra falada em ciano"],
  ["sem", "Sem legenda", "Para vídeo que já tem legenda. Tira também a frase na tela"],
];
/** Conferência do Claude Code. Não chama a IA. */
export function ClaudeStatus() {
  const { data, error, reload } = useApi<AiCheck>("/ai");
  const again = useAction();
  if (!data) return <span role="status" className={error ? "text-warn" : "text-soft"}>{error || "Conferindo o Claude Code…"}</span>;
  return <span className="block" role="status">
    <span className={{ ok: "text-good", warn: "text-warn", off: "text-bad" }[data.state]}>{data.message}</span>
    {data.version && <span className="text-soft"> Claude Code {data.version}</span>}
    {data.state !== "ok" && <button type="button" disabled={again.busy} onClick={() => again.run(reload)}
      className="ml-2 text-accent underline disabled:opacity-45">{again.busy ? "Conferindo…" : "Conferir de novo"}</button>}
  </span>;
}

/** Liga a procura por jogadas sem fala. */
export function Plays({ value, onChange }: { value: boolean; onChange: (value: boolean) => void }) {
  return <label className="flex gap-3 rounded-lg border border-line p-3 has-checked:border-accent has-checked:bg-accent/5">
    <input type="checkbox" checked={value} onChange={(e) => onChange(e.target.checked)} className="mt-1 accent-accent" />
    <span><span className="block">Procurar também jogadas sem fala</span>
      <span className="block text-sm text-soft">Para jogos. A IA olha imagens do vídeo, não só o texto. Elas vão para a sua conta do Claude, e o uso aumenta.</span></span>
  </label>;
}

/** Os estilos à mostra em Novo projeto; os outros ficam em "Ver todos". */
export const FIRST_STYLES: Clip["style"][] = ["pulo", "impacto", "cascata", "limpo"];
export const styleSample = (style: Clip["style"]) => (style === "sem" ? null : `/estilos/${style}`);
export const LAYOUTS: [Clip["layout"], string, string][] = [
  ["auto", "Automático", "Em live ou jogo, rosto em cima e o jogo embaixo. Sem câmera na tela, segue o rosto"],
  ["center", "Centro", "Recorta o meio da imagem"],
  ["blur", "Imagem inteira", "Com fundo desfocado"],
  ["camera", "Jogo com câmera", "Quem joga em cima, o jogo embaixo. Sem câmera na tela, usa a imagem inteira"],
];
