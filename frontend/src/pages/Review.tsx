import { useEffect, useMemo, useRef, useState, type RefObject } from "react";
import { unsaved } from "../App";
import { active, call, clock, useAction, useApi, type Caption, type Clip, type Detail, type Layout,
  type Project, type Style, type Texts } from "../api";
import { Badge, Button, Choice, Copy, Estimate, Fault, FIELD, Fold, LAYOUTS, Loading, Panel, Progress, STYLES, styleSample } from "../ui";
import { PostButtons } from "./Ready";

type Line = { text: string; strong: string; cut: number[] };
const lineOf = ({ text, strong, words }: Caption): Line => ({ text, strong, cut: words.filter((w) => w.cut).map((w) => w.id) });
/** Só o que o usuário mexeu. O resto vem sempre do servidor. */
type Draft = {
  start?: number; end?: number; hook?: string; layout?: Layout; style?: Style;
  lines: Record<number, Line>;
  youtube?: { title: string; description: string; hashtags: string };
  tiktok?: { caption: string; hashtags: string };
};
const CLEAN: Draft = { lines: {} };
const nameOf = <T extends string>(options: [T, string, string][], value: T) => options.find(([id]) => id === value)?.[1] ?? value;
const isDirty = ({ lines, ...rest }: Draft) =>
  Object.keys(lines).length > 0 || Object.values(rest).some((value) => value !== undefined);

export function Review({ id, workerOn }: { id: string; workerOn: boolean }) {
  const clip = useApi<Detail>(`/clips/${id}`);
  if (!clip.data) return clip.error ? <Fault text={clip.error} /> : <Loading />;
  return <Editor clip={clip.data} fault={clip.error} reload={clip.reload} workerOn={workerOn} />;
}

function Editor({ clip, fault, reload, workerOn }: {
  clip: Detail; fault: string; reload: () => Promise<void>; workerOn: boolean;
}) {
  const [draft, setDraft] = useState<Draft>(CLEAN);
  const dirty = isDirty(draft);
  const video = useRef<HTMLVideoElement>(null);
  const project = useApi<Project>(`/projects/${clip.project_id}`, (p) => (active(p.job) ? 1500 : 0));
  const siblings = useApi<Clip[]>(`/projects/${clip.project_id}/clips`);
  const { busy, error, run } = useAction();
  const job = project.data?.job;
  const running = active(job);
  useEffect(() => { unsaved.on = dirty; return () => { unsaved.on = false; }; }, [dirty]);
  // A prévia pronta aparece assim que sai, mesmo com outros cortes ainda na fila.
  useEffect(() => {
    if (!running) { void reload(); return; }
    const timer = setInterval(() => void reload(), 3000);
    return () => clearInterval(timer);
  }, [running, job?.id, reload]);

  const post = (what: string, body?: unknown) => run(async () => {
    try { await call("POST", `/clips/${clip.id}/${what}`, body); }
    finally { await Promise.all([reload(), project.reload()]); }
  });
  const save = () => run(async () => {
    const { lines, ...rest } = draft;
    const captions = Object.entries(lines).map(([line, value]) => ({ id: Number(line), ...value }));
    await call("PATCH", `/clips/${clip.id}`, { ...rest, ...(captions.length ? { captions } : {}) });
    await Promise.all([reload(), project.reload()]);
    setDraft(CLEAN);
  });
  const change = (part: Partial<Draft>) => setDraft((old) => ({ ...old, ...part }));

  const place = siblings.data?.findIndex((c) => c.id === clip.id) ?? -1;
  const before = siblings.data?.[place - 1], next = place >= 0 ? siblings.data?.[place + 1] : undefined;
  const { version } = clip;
  const canApprove = clip.status === "ready" && !dirty && !busy;
  return <>
    <div className="flex flex-wrap items-center justify-between gap-3">
      <a href={`#/projeto/${clip.project_id}`} className="text-accent underline">Voltar aos cortes</a>
      <nav aria-label="Outros cortes" className="flex gap-4">
        {before && <a href={`#/corte/${before.id}`} className="text-accent underline">Corte {before.position}</a>}
        {next && <a href={`#/corte/${next.id}`} className="text-accent underline">Corte {next.position}</a>}
      </nav>
    </div>
    <h1 className="text-2xl font-bold">{clip.position}. {clip.title}</h1>
    <Fault text={fault} />
    <div className="grid items-start gap-6 md:grid-cols-[minmax(15rem,20rem)_1fr]">
      <div className="space-y-4 md:sticky md:top-3 md:-m-1 md:max-h-[calc(100dvh/var(--zoom,1)-1.5rem)] md:overflow-y-auto md:p-1">
        {version?.preview_url
          ? <video key={version.preview_url} ref={video} src={version.preview_url} controls aria-label="Prévia do corte"
            className={`aspect-9/16 w-full rounded-xl bg-black ${clip.risks ? "max-h-[calc(50dvh/var(--zoom,1))]" : "max-h-[calc(62dvh/var(--zoom,1))]"}`} />
          : <div className="grid aspect-9/16 max-h-[calc(62dvh/var(--zoom,1))] w-full place-items-center rounded-xl bg-black text-soft">Prévia ainda não gerada</div>}
        <div className="flex flex-wrap items-center gap-3"><Badge clip={clip} />
          <span className="text-sm text-soft">{clock(version?.seconds ?? clip.end - clip.start)}
            {version && `, versão ${version.number}`}</span></div>
        {!clip.preview_outdated && version && version.warnings.length > 0 && <div className="text-sm text-warn">
          <p>Confira antes de aprovar:</p>
          <ul className="list-disc pl-5">{version.warnings.map((text) => <li key={text}>{text}</li>)}</ul></div>}
        {clip.risks && <div className="rounded-lg border border-warn/50 p-3 text-sm">
          <p className="font-semibold text-warn">A IA pediu para conferir</p><p className="mt-1">{clip.risks}</p></div>}
        {clip.approval_fell && clip.status !== "rejected" &&
          <p className="text-sm text-warn">A aprovação caiu porque algo mudou. Assista e aprove de novo.</p>}
        {clip.preview_outdated && clip.status !== "rejected" && !running &&
          <Button className="w-full" disabled={busy} onClick={() => run(async () => {
            await call("POST", `/projects/${clip.project_id}/previews`); await project.reload();
          })}>Atualizar prévia</Button>}
        {clip.status === "ready" && <Button look="main" className="w-full" disabled={!canApprove}
          onClick={() => post("approve", { version_id: version!.id, preview_sha256: version!.preview_sha256, texts_sha256: clip.texts_sha256 })}>
          Aprovar este corte</Button>}
        {clip.status === "ready" && dirty && <p className="text-sm text-soft">Salve ou descarte as mudanças para aprovar.</p>}
        {clip.status === "approved" && <Button look="main" className="w-full" disabled={busy || running} onClick={() => post("export")}>Gerar vídeo final</Button>}
        {clip.status === "exported" && <PostButtons clip={clip} />}
        {clip.status === "ready" || clip.status === "draft"
          ? <Button look="danger" className="w-full" disabled={busy} onClick={() => post("reject")}>Rejeitar</Button>
          : <Button className="w-full" disabled={busy} onClick={() => post("reopen")}>
            {clip.status === "rejected" ? "Voltar a revisar" : "Retirar aprovação"}</Button>}
        <Fault text={error} />
        {job && running && <Progress job={job} workerOn={workerOn} after={project.reload} />}
        {job?.status === "failed" && <Progress job={job} workerOn={workerOn} after={project.reload} />}
      </div>

      <fieldset disabled={busy} className="min-w-0 space-y-6">
        <legend className="sr-only">Edição do corte</legend>
        <Captions clip={clip} lines={draft.lines} video={video} onChange={(lines) => change({ lines })} />
        <Posts clip={clip} draft={draft} onChange={change} />
        <Fold title="Frase na tela" value={(draft.hook ?? clip.hook) || "Nenhuma"} note="Opcional. Aparece em uma caixa nos primeiros 4 segundos. Vazio: só a legenda.">
          <input aria-label="Frase na tela" maxLength={70} value={draft.hook ?? clip.hook} onChange={(e) => change({ hook: e.target.value })} className={FIELD} />
        </Fold>
        <Range clip={clip} start={draft.start ?? clip.start} end={draft.end ?? clip.end} onChange={change} />
        <Fold title="Visual" value={`${nameOf(STYLES, draft.style ?? clip.style)}, ${nameOf(LAYOUTS, draft.layout ?? clip.layout)}`}><div className="space-y-6">
          <Choice name="style" legend="Legenda" value={draft.style ?? clip.style} options={STYLES} picture={styleSample} onChange={(style) => change({ style })} />
          <Choice name="layout" legend="Enquadramento" value={draft.layout ?? clip.layout} options={LAYOUTS} onChange={(layout) => change({ layout })} />
        </div></Fold>
        <Why clip={clip} />
      </fieldset>
    </div>
    {dirty && <div className="sticky bottom-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-accent bg-panel p-4 shadow-xl shadow-black/50">
      <span>Mudanças não salvas. {["approved", "exported"].includes(clip.status) ? "Salvar derruba a aprovação." : ""}</span>
      <span className="flex gap-2"><Button disabled={busy} onClick={() => setDraft(CLEAN)}>Descartar</Button>
        <Button look="main" disabled={busy} onClick={save}>{busy ? "Salvando…" : "Salvar"}</Button></span>
    </div>}
  </>;
}

function Captions({ clip, lines, video, onChange }: {
  clip: Detail; lines: Record<number, Line>; video: RefObject<HTMLVideoElement | null>;
  onChange: (lines: Record<number, Line>) => void;
}) {
  const now = useCurrent(clip.captions, video, clip.version?.preview_url);
  const set = (caption: Caption, line: Line) => {
    const next = { ...lines };
    if (JSON.stringify(line) === JSON.stringify(lineOf(caption))) delete next[caption.id];
    else next[caption.id] = line;
    onChange(next);
  };
  const suggested = clip.captions.flatMap((c) => c.words.filter((w) => w.hint && !(lines[c.id] ?? lineOf(c)).cut.includes(w.id)));
  return <Panel title="Legenda" note="Clique no tempo para ouvir. Linha vazia não aparece no vídeo. Destaque é a palavra que ganha força. “Tirar fala” corta o som e a imagem.">
    {suggested.length > 0 && <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line p-3 text-sm">
      <p>Sugestão: tirar {suggested.length === 1 ? "1 palavra que parece" : `${suggested.length} palavras que parecem`} vício de fala
        ou repetição: “{suggested.map((w) => w.text).join(" ")}”. <Estimate /></p>
      <Button onClick={() => onChange(clip.captions.reduce((next, caption) => {
        const line = next[caption.id] ?? lineOf(caption), extra = caption.words.filter((w) => w.hint && !line.cut.includes(w.id)).map((w) => w.id);
        return extra.length ? { ...next, [caption.id]: { ...line, cut: [...line.cut, ...extra].sort((a, b) => a - b) } } : next;
      }, lines))}>Marcar para tirar</Button></div>}
    <ol className="space-y-2">{clip.captions.map((caption) => {
      const line = lines[caption.id] ?? lineOf(caption);
      const all = line.cut.length === caption.words.length;
      const words = [...new Set(line.text.split(/\s+/).filter(Boolean))];
      return <li key={caption.id} className={`rounded-lg border p-2.5 ${caption.id === now ? "border-accent" : "border-line"}`}>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <button type="button" disabled={caption.at == null} className="shrink-0 text-accent underline disabled:opacity-50"
            aria-label={`Ouvir a linha em ${clock(caption.at ?? 0)}`}
            onClick={() => { if (video.current) { video.current.currentTime = caption.at!; void video.current.play(); } }}>
            {clock(caption.at ?? 0)}</button>
          <textarea rows={1} maxLength={300} aria-label={`Texto da linha em ${clock(caption.at ?? 0)}`} value={line.text}
            placeholder={caption.pending ? "Escreva a tradução" : ""} className={`${FIELD} min-w-0 flex-1 basis-60 resize-none field-sizing-content`}
            onChange={(e) => set(caption, { ...line, text: e.target.value })} />
        <label className="flex items-center gap-2 text-sm text-soft">Destaque
          <select aria-label="Palavra em destaque" value={words.includes(line.strong) ? line.strong : ""} onChange={(e) => set(caption, { ...line, strong: e.target.value })}
            className="w-32 rounded border border-control bg-base px-2 py-1 text-ink">
            <option value="">Nenhuma</option>{words.map((word) => <option key={word}>{word}</option>)}
          </select></label>
        </div>
        <details open={line.cut.length > 0 || undefined} className="mt-2 text-sm">
          <summary className="cursor-pointer text-soft">Tirar fala{line.cut.length > 0 && ` (${all ? "linha toda" : line.cut.length})`}</summary>
          <p className="mt-2 text-soft">Clique nas palavras que devem sair do vídeo. Clique de novo para devolver.{clip.captions.some((c) => c.heard !== c.text) && " Se a legenda for tradução, ajuste também o texto da linha."}</p>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {caption.words.map((word) => {
              const cut = line.cut.includes(word.id);
              return <button key={word.id} type="button" aria-pressed={cut} aria-label={`${cut ? "Devolver" : "Tirar"} ${word.text}`}
                className={`rounded border px-2 py-0.5 ${cut ? "border-bad text-bad line-through" : "border-control"}`}
                onClick={() => set(caption, { ...line, cut: cut ? line.cut.filter((id) => id !== word.id) : [...line.cut, word.id].sort((a, b) => a - b) })}>
                {word.text}</button>;
            })}
            <button type="button" className="px-2 py-0.5 text-accent underline"
              onClick={() => set(caption, { ...line, cut: all ? [] : caption.words.map((w) => w.id) })}>{all ? "Devolver a linha" : "Tirar a linha toda"}</button>
          </div>
        </details>
        {caption.pending && <p className="mt-2 text-sm text-warn">Sem tradução: esta fala fica sem legenda. Foi ouvido: “{caption.heard}”</p>}
      </li>;
    })}</ol>
    {!clip.captions.length && <p className="text-soft">Não há fala neste trecho.</p>}
  </Panel>;
}

/** Linha que está sendo falada na prévia. */
function useCurrent(captions: Caption[], video: RefObject<HTMLVideoElement | null>, source?: string | null) {
  const [id, setId] = useState<number | null>(null);
  useEffect(() => {
    const player = video.current;
    if (!player) return;
    const tick = () => setId(captions.findLast((c) => c.at != null && c.at <= player.currentTime + 0.05)?.id ?? null);
    player.addEventListener("timeupdate", tick);
    return () => player.removeEventListener("timeupdate", tick);
  }, [captions, video, source]);
  return id;
}

function Range({ clip, start, end, onChange }: {
  clip: Detail; start: number; end: number; onChange: (part: { start?: number; end?: number }) => void;
}) {
  const set = (side: "start" | "end", value: number) => {
    const rounded = Math.max(Math.round(value * 1000) / 1000, 0);
    onChange({ [side]: rounded === clip[side] ? undefined : rounded });
  };
  const list = useRef<HTMLOListElement>(null);
  const show = () => { // Abre a conversa já no trecho do corte, sem rolar a página.
    const box = list.current, first = box?.querySelector<HTMLElement>("[data-inside]");
    if (box && first) box.scrollTop += (first.getBoundingClientRect().top - box.getBoundingClientRect().top) / (box.currentCSSZoom ?? 1) - 80;
  };
  const seconds = end - start;
  const wrong = seconds < 3 || seconds > 180;
  const nudge = (side: "start" | "end", value: number) => <span className="flex items-center gap-2">
    <Button className="px-3" aria-label={`${side === "start" ? "Começar" : "Terminar"} meio segundo antes`} onClick={() => set(side, value - 0.5)}>−0,5 s</Button>
    <span className="w-16 text-center tabular-nums">{clock(value)},{Math.floor((value % 1) * 10)}</span>
    <Button className="px-3" aria-label={`${side === "start" ? "Começar" : "Terminar"} meio segundo depois`} onClick={() => set(side, value + 0.5)}>+0,5 s</Button>
  </span>;
  return <Fold title="Início e fim" alert={wrong} onOpen={show}
    value={`${clock(start)} a ${clock(end)}, ${Math.round(seconds)} s${wrong ? ": precisa ter de 3 a 180" : ""}`} note="Tempos do vídeo original. Escolha a frase em que o corte começa e a em que termina.">
    <div className="flex flex-wrap gap-x-8 gap-y-3">
      <span className="flex items-center gap-3">Começa {nudge("start", start)}</span>
      <span className="flex items-center gap-3">Termina {nudge("end", end)}</span>
    </div>
    <p className={`mt-3 text-sm ${wrong ? "text-bad" : "text-soft"}`} role={wrong ? "alert" : undefined}>
      {wrong ? "O corte precisa ter de 3 a 180 segundos." : `${Math.round(seconds)} segundos${clip.kind === "jogada" ? ". Numa jogada, as pausas ficam." : " antes de tirar as pausas."}`}</p>
    <ol ref={list} className="mt-4 max-h-96 space-y-1 overflow-y-auto pr-2" tabIndex={0} aria-label="Conversa em volta do corte">
      {clip.around.map((line) => {
        const middle = (line.start + line.end) / 2, inside = middle >= start && middle <= end;
        return <li key={line.id} data-inside={inside || undefined} className={`rounded-lg border-l-4 px-3 py-2 ${inside ? "border-accent bg-base" : "border-line text-soft"}`}>
          <span className="text-sm tabular-nums">{clock(line.start)}</span> {line.text}
          <span className="mt-1 flex gap-4 text-sm">
            <button type="button" className="text-accent underline" aria-label={`Começar em ${clock(line.start)}`} onClick={() => set("start", line.start)}>Começar aqui</button>
            <button type="button" className="text-accent underline" aria-label={`Terminar em ${clock(line.end)}`} onClick={() => set("end", line.end)}>Terminar aqui</button>
          </span></li>;
      })}
    </ol>
  </Fold>;
}

const flat = ({ youtube, tiktok }: Texts) => ({
  youtube: { ...youtube, hashtags: youtube.hashtags.join(" ") }, tiktok: { ...tiktok, hashtags: tiktok.hashtags.join(" ") },
});

function Posts({ clip, draft, onChange }: { clip: Detail; draft: Draft; onChange: (part: Partial<Draft>) => void }) {
  const saved = useMemo(() => flat(clip.texts), [clip.texts]);
  const youtube = draft.youtube ?? saved.youtube, tiktok = draft.tiktok ?? saved.tiktok;
  const same = (a: object, b: object) => JSON.stringify(a) === JSON.stringify(b);
  const setYouTube = (part: Partial<typeof youtube>) => {
    const next = { ...youtube, ...part };
    onChange({ youtube: same(next, saved.youtube) ? undefined : next });
  };
  const setTikTok = (part: Partial<typeof tiktok>) => {
    const next = { ...tiktok, ...part };
    onChange({ tiktok: same(next, saved.tiktok) ? undefined : next });
  };
  const changed = draft.youtube || draft.tiktok;
  return <Panel title="Textos para postar">
    <div className="space-y-6">
      <fieldset className="space-y-3"><legend className="mb-1 font-semibold">YouTube</legend>
        <label className="block">Título <span className="text-sm text-soft">({youtube.title.length} de 100)</span>
          <input maxLength={100} value={youtube.title} onChange={(e) => setYouTube({ title: e.target.value })} className={`${FIELD} mt-1`} /></label>
        <label className="block">Descrição
          <textarea rows={3} maxLength={4000} value={youtube.description} onChange={(e) => setYouTube({ description: e.target.value })} className={`${FIELD} mt-1`} /></label>
        <label className="block">Hashtags
          <input maxLength={300} value={youtube.hashtags} onChange={(e) => setYouTube({ hashtags: e.target.value })} className={`${FIELD} mt-1`} /></label>
      </fieldset>
      <fieldset className="space-y-3"><legend className="mb-1 font-semibold">TikTok</legend>
        <label className="block">Texto
          <textarea rows={2} maxLength={2000} value={tiktok.caption} onChange={(e) => setTikTok({ caption: e.target.value })} className={`${FIELD} mt-1`} /></label>
        <label className="block">Hashtags do TikTok
          <input maxLength={300} value={tiktok.hashtags} onChange={(e) => setTikTok({ hashtags: e.target.value })} className={`${FIELD} mt-1`} /></label>
        <p className="text-sm text-soft">Use até 5: há relatos de que o TikTok não aceita mais.</p>
      </fieldset>
      {changed ? <p className="text-sm text-soft">Salve para copiar os textos novos.</p>
        : clip.status !== "exported" && <div className="flex flex-wrap gap-2">
          <Copy text={clip.texts.youtube.title} label="Copiar título" />
          <Copy text={clip.youtube_description} label="Copiar descrição" />
          <Copy text={clip.tiktok_text} label="Copiar texto do TikTok" /></div>}
    </div>
  </Panel>;
}

function Why({ clip }: { clip: Detail }) {
  return <Fold title="Por que este trecho" value={`Sugestão: ${clip.platform.name}`}>
    <p>{clip.reason}</p>
    <p className="mt-3">Sugestão: {clip.platform.name}. <span className="text-soft">{clip.platform.why}</span></p>
    <p className="mt-4 text-sm text-soft">Notas de 0 a 10 dadas pela IA. Não preveem resultado. <Estimate /></p>
    <dl className="mt-2 flex flex-wrap gap-x-6 gap-y-1">{Object.entries(clip.scores).map(([name, value]) =>
      <div key={name} className="flex gap-2"><dt className="text-soft">{name === "conclusao" ? "conclusão" : name}</dt><dd className="font-semibold">{value}</dd></div>)}</dl>
  </Fold>;
}
