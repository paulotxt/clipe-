import { call, clock, moment, useAction, useApi, type Clip, type Publication } from "../api";
import { Button, Copy, Empty, Fault, Loading, Panel } from "../ui";

export function Ready() {
  const { data, error } = useApi<Clip[]>("/ready");
  return <>
    <h1 className="text-2xl font-bold">Publicações</h1>
    <History />
    <h2 className="text-lg font-semibold">Prontos para postar</h2>
    <Fault text={error} />
    {!data ? !error && <Loading />
      : !data.length ? <Empty>Nada pronto ainda. Aprove um corte e gere o vídeo final para ele aparecer aqui.</Empty>
      : <ul className="space-y-4">{data.map((clip) => <Item key={clip.id} clip={clip} />)}</ul>}
  </>;
}

const PRIVACY = { private: "privado", unlisted: "não listado", public: "público" };
const busy = (row: Publication) => ["pending", "sending", "processing"].includes(row.status);

/** Diz só o que o YouTube confirmou. */
function situation(row: Publication): [string, string] {
  const seen = row.remote_privacy;
  if (row.status === "sent") {
    if (row.publish_at && seen === "private") {
      return new Date(row.publish_at) > new Date()
        ? [`Agendado para ${moment(row.publish_at)}`, "text-good"]
        : ["A hora marcada passou e ainda consta como privado. Confira no YouTube", "text-warn"];
    }
    if (seen === "public") return ["Publicado para todos", "text-good"];
    return [`No YouTube, ${seen ? PRIVACY[seen] : "privacidade não informada"}`, "text-good"];
  }
  return {
    pending: ["Na fila", "text-accent"], sending: ["Enviando", "text-accent"],
    processing: ["Recebido, em processamento no YouTube", "text-accent"], failed: ["Falhou", "text-bad"],
    cancelled: ["Cancelado", "text-soft"], uncertain: ["Incerto", "text-warn"], removed: ["Saiu do YouTube", "text-soft"],
  }[row.status] as [string, string];
}

function History() {
  const { data, error, reload } = useApi<Publication[]>("/publications", (rows) => rows.some(busy) ? 2000 : 30000);
  if (!data?.length) return <Fault text={error} />;
  return <Panel title="Envios">
    <Fault text={error} />
    <ul className="divide-y divide-line">{data.map((row) => <Sent key={row.id} row={row} reload={reload} />)}</ul>
  </Panel>;
}

function Sent({ row, reload }: { row: Publication; reload: () => void }) {
  const action = useAction();
  const [name, look] = situation(row);
  const act = (what: string) => action.run(async () => { await call("POST", `/publications/${row.id}/${what}`); reload(); });
  const percent = Math.round(row.progress * 100);
  return <li className="space-y-2 py-4 first:pt-0 last:pb-0">
    <p className="flex flex-wrap justify-between gap-x-6"><span className="font-semibold">{row.title}</span>
      <span aria-live="polite" className={look}>{name}</span></p>
    <p className="text-sm text-soft">YouTube, canal {row.channel_title}. Pedido em {moment(row.created_at)} como {PRIVACY[row.privacy]}
      {row.publish_at && `, agendado para ${moment(row.publish_at)}`}.</p>
    {row.status === "sending" && <div role="progressbar" aria-label={`Envio de ${row.title}`} aria-valuenow={percent} aria-valuemin={0}
      aria-valuemax={100} className="h-2 overflow-hidden rounded-full bg-line"><div className="h-full bg-accent" style={{ width: `${percent}%` }} /></div>}
    {row.status !== "sent" && <p className="text-sm">{row.message}</p>}
    {row.cancel_requested && ["processing", "sent"].includes(row.status) &&
      <p className="text-sm text-warn">O cancelamento chegou tarde: o envio já tinha terminado. Se não quer o vídeo, apague no YouTube Studio.</p>}
    {row.status === "sent" && row.remote_privacy && !row.publish_at && row.remote_privacy !== row.privacy &&
      <p className="text-sm text-warn">Você pediu {PRIVACY[row.privacy]}, mas o YouTube informa {PRIVACY[row.remote_privacy]}.</p>}
    <div className="flex flex-wrap items-center gap-3">
      {row.url && row.status !== "removed" && <a href={row.url} target="_blank" rel="noreferrer" className="text-accent underline">Abrir no YouTube</a>}
      {(row.status === "pending" || row.status === "sending") && <Button disabled={action.busy || row.cancel_requested} onClick={() => act("cancel")}>
        {row.cancel_requested ? "Cancelando…" : "Cancelar envio"}</Button>}
      {["processing", "sent", "uncertain"].includes(row.status) && <Button disabled={action.busy} onClick={() => act("check")}>Conferir no YouTube</Button>}
      {row.status === "uncertain" && <>
        <a href="https://studio.youtube.com" target="_blank" rel="noreferrer" className="text-accent underline">Abrir o YouTube Studio</a>
        <Button look="danger" disabled={action.busy} onClick={() => {
          if (confirm("Você olhou no YouTube Studio e o vídeo não está lá? Se estiver, enviar de novo cria uma cópia.")) void act("release");
        }}>O vídeo não está lá</Button></>}
    </div>
    <Fault text={action.error} />
  </li>;
}

function Item({ clip }: { clip: Clip }) {
  return <li className="flex flex-col gap-5 rounded-xl border border-line bg-panel p-5 sm:flex-row">
    <video src={clip.final_url!} controls preload="metadata" aria-label={`Vídeo final: ${clip.title}`} className="aspect-9/16 w-40 shrink-0 self-start rounded-lg bg-black" />
    <div className="min-w-0 space-y-3">
      <h3 className="font-semibold">{clip.title}</h3>
      <p className="text-sm text-soft">{clip.project_name}, {clock(clip.version!.seconds)}. Sugestão: {clip.platform.name}. {clip.platform.why}</p>
      {clip.youtube_marked_at && <p className="text-sm text-good">YouTube: você marcou como postado em {moment(clip.youtube_marked_at)}</p>}
      {clip.tiktok_marked_at && <p className="text-sm text-good">TikTok: você marcou como postado em {moment(clip.tiktok_marked_at)}</p>}
      {clip.tiktok_older_marked_at && <p className="text-sm text-warn">TikTok: você marcou outra versão deste corte como postada em {moment(clip.tiktok_older_marked_at)}</p>}
      <PostButtons clip={clip} />
      <a href={`#/corte/${clip.id}`} className="inline-block text-accent underline">Abrir a revisão</a>
    </div>
  </li>;
}

export function FinalVideo({ clip }: { clip: Clip }) {
  const { busy, error, run } = useAction();
  return <div className="space-y-3">
    <div className="flex flex-wrap gap-2">
      <a href={`${clip.final_url}&download=true`} className="rounded-lg border border-control px-4 py-2 font-semibold hover:bg-line">Baixar vídeo final</a>
      <Button disabled={busy} onClick={() => run(() => call("POST", `/clips/${clip.id}/folder`))}>Abrir pasta</Button>
    </div>
    <Fault text={error} />
  </div>;
}

export const POST = "inline-block rounded-lg bg-accent px-4 py-2 text-center font-semibold text-black hover:brightness-110";

/** O caminho para postar e, abaixo, o vídeo e os textos avulsos. */
export function PostButtons({ clip }: { clip: Clip }) {
  return <div className="space-y-3">
    <div className="flex flex-wrap gap-2">
      <a href={`#/publicar/${clip.id}`} aria-label={`Postar no YouTube: ${clip.title}`} className={POST}>Postar no YouTube</a>
      <a href={`#/tiktok/${clip.id}`} aria-label={`Postar no TikTok: ${clip.title}`} className={POST}>Postar no TikTok</a>
      <a href="#/cronograma" className="rounded-lg border border-control px-4 py-2 font-semibold hover:bg-line">Cronograma</a>
    </div>
    <FinalVideo clip={clip} />
    <div className="flex flex-wrap gap-2">
      <Copy text={clip.texts.youtube.title} label="Copiar título do YouTube" />
      <Copy text={clip.youtube_description} label="Copiar descrição do YouTube" />
      <Copy text={clip.tiktok_text} label="Copiar texto do TikTok" />
    </div>
  </div>;
}
