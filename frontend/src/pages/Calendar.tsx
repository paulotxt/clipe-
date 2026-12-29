import { useState } from "react";
import { call, localInput, moment, useAction, useApi, type Network, type Schedule } from "../api";
import { Button, Empty, Fault, FIELD, Loading, Panel } from "../ui";
import { PlanField } from "./Manual";

const NAMES: Record<Network, string> = { youtube: "YouTube", tiktok: "TikTok" };
const PAGES: Record<Network, string> = { youtube: "publicar", tiktok: "tiktok" };
type Item = Schedule["items"][number];

export const late = (item: Item) => item.state === "planned" && new Date(item.planned_at) <= new Date();

/** "Agendado" só quando o YouTube confirmou. O resto é plano do usuário. */
function situation(item: Item): [string, string] {
  if (late(item)) return ["Hora de postar", "text-warn"];
  return ({
    planned: ["Planejado", "text-accent"], posted: ["Postado", "text-good"],
    scheduled: ["Agendado no YouTube: sai sozinho", "text-good"], check: ["Confira em Publicações", "text-warn"],
    blocked: ["Precisa de aprovação e vídeo final", "text-warn"],
  } as const)[item.state] as unknown as [string, string];
}

export function Calendar() {
  const { data, error, setData } = useApi<Schedule>("/schedule", 60000);
  if (!data) return error ? <Fault text={error} /> : <Loading />;
  const open = data.items.filter((item) => item.state !== "posted");
  const done = data.items.filter((item) => item.state === "posted").reverse();
  return <>
    <h1 className="text-2xl font-bold">Cronograma</h1>
    <p className="text-soft">Quando você pretende postar cada corte. É um lembrete: o Clipper avisa aqui e, na hora, quem posta é você.
      A exceção é o que aparece como agendado no YouTube, que sai sozinho.</p>
    <Fault text={error} />
    {data.free.length > 0 && <Spread free={data.free} after={setData} />}
    {!data.items.length && !data.free.length && <Empty>Nada para planejar ainda. Aprove um corte e gere o vídeo final para ele entrar aqui.</Empty>}
    {open.length > 0 && <Panel title="Próximas postagens"><ul className="divide-y divide-line">
      {open.map((item) => <Row key={item.clip_id + item.platform} item={item} after={setData} />)}</ul></Panel>}
    {done.length > 0 && <Panel title="Já postados"><ul className="divide-y divide-line">
      {done.map((item) => <Row key={item.clip_id + item.platform} item={item} after={setData} />)}</ul></Panel>}
  </>;
}

function Row({ item, after }: { item: Item; after: (data: Schedule) => void }) {
  const [name, look] = situation(item);
  const network = NAMES[item.platform];
  const link = item.state === "blocked" ? [`#/corte/${item.clip_id}`, "Abrir a revisão"]
    : item.state === "planned" ? [`#/${PAGES[item.platform]}/${item.clip_id}`, `Postar no ${network}`] : ["#/publicacoes", "Ver em Publicações"];
  return <li className="space-y-3 py-4 first:pt-0 last:pb-0">
    <p className="flex flex-wrap justify-between gap-x-6"><span className="font-semibold">{moment(item.planned_at)} · {network}</span>
      <span className={look}>{name}</span></p>
    <p>{item.title} <span className="text-sm text-soft">{item.project_name}</span></p>
    {(item.state === "planned" || item.state === "blocked") && <PlanField clip_id={item.clip_id} platform={item.platform}
      planned_at={item.planned_at} title={`${item.title}, ${network}`} after={after} />}
    <a href={link[0]} aria-label={`${link[1]}: ${item.title}`} className="inline-block text-accent underline">{link[1]}</a>
  </li>;
}

/** Distribui o que falta: um corte por vez, com o mesmo horário e intervalo. */
function Spread({ free, after }: { free: Schedule["free"]; after: (data: Schedule) => void }) {
  const [first, setFirst] = useState(() => {
    const day = new Date();
    day.setDate(day.getDate() + 1);
    day.setHours(18, 0, 0, 0);
    return localInput(day.toISOString());
  });
  const [every, setEvery] = useState(1);
  const [networks, setNetworks] = useState<Record<Network, boolean>>({ youtube: true, tiktok: true });
  const { busy, error, run } = useAction();
  const chosen = free.filter((f) => networks[f.platform]);
  const clips = [...new Set(chosen.map((f) => f.clip_id))];
  const date = (place: number) => {
    const day = new Date(first);
    day.setDate(day.getDate() + place * every); // No relógio local: o horário não muda com o fuso.
    return day;
  };
  const ok = first && clips.length > 0;
  return <Panel title="Montar cronograma" note="Distribui os cortes prontos que ainda não têm data. Depois dá para mudar um por um.">
    <div className="space-y-5">
      <div className="flex flex-wrap gap-5">
        <label className="block w-60">Primeira postagem
          <input type="datetime-local" value={first} onChange={(e) => setFirst(e.target.value)} className={`${FIELD} mt-1 scheme-dark`} /></label>
        <label className="block w-60">Intervalo
          <select value={every} onChange={(e) => setEvery(Number(e.target.value))} className={`${FIELD} mt-1`}>
            <option value={1}>Um corte por dia</option><option value={2}>Um a cada 2 dias</option>
            <option value={3}>Um a cada 3 dias</option><option value={7}>Um por semana</option></select></label>
      </div>
      <div className="flex gap-6">{(["youtube", "tiktok"] as const).map((name) => <label key={name} className="flex items-center gap-2">
        <input type="checkbox" checked={networks[name]} onChange={(e) => setNetworks({ ...networks, [name]: e.target.checked })} className="accent-accent" />{NAMES[name]}</label>)}</div>
      <p className="text-sm text-soft">{!clips.length ? "Nenhum corte sem data nas redes escolhidas."
        : !first ? "Escolha o dia e a hora da primeira postagem."
        : clips.length === 1 ? `1 corte, em ${moment(date(0).toISOString())}.`
        : `${clips.length} cortes, de ${moment(date(0).toISOString())} a ${moment(date(clips.length - 1).toISOString())}.`}</p>
      <Fault text={error} />
      <Button look="main" disabled={busy || !ok} onClick={() => run(async () => after(await call<Schedule>("POST", "/schedule",
        chosen.map((f) => ({ clip_id: f.clip_id, platform: f.platform, planned_at: date(clips.indexOf(f.clip_id)).toISOString() })))))}>
        Montar cronograma</Button>
    </div>
  </Panel>;
}
