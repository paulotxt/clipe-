import { useState } from "react";
import { call, clock, day, useAction, useApi, type Learned, type Network, type Post } from "../api";
import { Button, Empty, Estimate, Fault, FIELD, Loading, Panel } from "../ui";

const NETWORKS: [Network, string][] = [["youtube", "YouTube"], ["tiktok", "TikTok"]];

export function Performance() {
  const { data, error, setData } = useApi<Learned>("/performance");
  return <>
    <h1 className="text-2xl font-bold">Desempenho</h1>
    <p className="max-w-3xl text-soft">Anote quantas visualizações cada vídeo teve. Com o tempo, o Clipper compara os seus próprios vídeos e mostra o que se destacou.</p>
    <Fault text={error} />
    {!data ? !error && <Loading /> : <>
      <Tips data={data} />
      <References data={data.references} />
      <Panel title="Seus vídeos" note="Os números são digitados por você. O Clipper não consulta o YouTube nem o TikTok.">
        {data.posts.length
          ? <ul className="divide-y divide-line">{data.posts.map((post) => <Item key={post.final_sha256} post={post} done={setData} />)}</ul>
          : <Empty>Nenhum vídeo final ainda. Quando um ficar pronto, ele aparece aqui.</Empty>}
      </Panel>
    </>}
  </>;
}

function Tips({ data }: { data: Learned }) {
  return <Panel title="O que os seus números mostram">
    <div className="grid gap-6 sm:grid-cols-2">{data.platforms.map((p) => <section key={p.platform} className="space-y-3">
      <h3 className="font-semibold">{p.name}</h3>
      {p.used < p.needed
        ? <p className="text-soft">Poucos dados: {p.used} de {p.needed} vídeos anotados com pelo menos {p.min_days} dias no ar.
          Com menos que isso, não dá para comparar.</p>
        : !p.tips.length
          ? <p className="text-soft">Nenhuma diferença clara nos {p.used} vídeos comparados.</p>
          : p.tips.map((tip) => <div key={tip.feature} className="space-y-1">
            <p>Vídeos {tip.group} foram mais vistos. <Estimate /></p>
            <p className="text-sm text-soft">No meio do grupo, {tip.median.toLocaleString("pt-BR")} visualizações ({tip.count} vídeos).
              Nos demais, {tip.others_median.toLocaleString("pt-BR")} ({tip.others_count} vídeos). Origem: seus números, até {day(tip.date)}.</p>
          </div>)}
      {p.tips.length > 0 && <p className="text-sm text-soft">É uma comparação do que já aconteceu, não uma previsão. São poucos vídeos, então pode ser sorte. O tempo no ar também pesa: um vídeo antigo teve mais dias para ser visto.</p>}
    </section>)}</div>
  </Panel>;
}

function References({ data }: { data: Learned["references"] }) {
  const { busy, error, run } = useAction();
  return <Panel title="Referências de fora" note="Dicas publicadas por outros, não resultados seus. Você pode editar a lista.">
    <div className="space-y-4">
      {data.problems.map((text) => <Fault key={text} text={text} />)}
      <ul className="space-y-4">{data.items.map((item, i) => <li key={i} className="space-y-1">
        <p>{item.dica} <Estimate /></p>
        <p className="text-sm text-soft">{item.rede}. <a href={item.link} target="_blank" rel="noreferrer" className="text-accent underline">{item.fonte}</a>, {day(item.data)}.
          {item.outdated && <span className="text-warn"> Desatualizada: tem mais de 6 meses.</span>}</p>
      </li>)}</ul>
      <Button disabled={busy} onClick={() => run(() => call("POST", "/references/open"))}>Editar no Bloco de Notas</Button>
      <p className="text-sm text-soft">Depois de salvar, recarregue esta página. Cada dica precisa de fonte, link e data.</p>
      <Fault text={error} />
    </div>
  </Panel>;
}

type Done = (data: Learned) => void;

function Item({ post, done }: { post: Post; done: Done }) {
  return <li className="space-y-3 py-5 first:pt-0 last:pb-0">
    <div><h3 className="font-semibold">{post.title}</h3>
      <p className="text-sm text-soft">{post.project_name}, {clock(post.seconds)}, {post.kind}</p></div>
    <div className="grid gap-4 lg:grid-cols-2">{NETWORKS.map(([id, name]) =>
      <Numbers key={`${id}${post.results[id]?.noted_on}${post.results[id]?.views}`} post={post} network={id} name={name} done={done} />)}</div>
  </li>;
}

function Numbers({ post, network, name, done }: { post: Post; network: Network; name: string; done: Done }) {
  const noted = post.results[network];
  const [on, setOn] = useState(noted?.posted_on ?? post.suggested_on[network] ?? "");
  const [views, setViews] = useState(noted ? String(noted.views) : "");
  const { busy, error, run } = useAction();
  const target = { platform: network, final_sha256: post.final_sha256 };
  const field = `${network}-${post.final_sha256}`;
  return <form className="space-y-2" onSubmit={(event) => {
    event.preventDefault();
    void run(async () => done(await call<Learned>("PUT", "/performance", { ...target, posted_on: on, views: Number(views.replace(/[.\s]/g, "")) })));
  }}>
    <div className="flex flex-wrap items-end gap-2">
      <label htmlFor={`${field}-on`} className="text-sm">{name}, postado em
        <input id={`${field}-on`} type="date" required value={on} onChange={(e) => setOn(e.target.value)} className={`${FIELD} mt-1`} /></label>
      <label htmlFor={`${field}-views`} className="w-36 text-sm">Visualizações
        <input id={`${field}-views`} inputMode="numeric" required pattern="[0-9.\s]*[0-9][0-9.\s]*" title="Só números" value={views}
          onChange={(e) => setViews(e.target.value)} className={`${FIELD} mt-1`} /></label>
      <Button type="submit" disabled={busy} aria-label={`Salvar ${name}: ${post.title}`}>Salvar</Button>
      {noted && <Button disabled={busy} aria-label={`Apagar números do ${name}: ${post.title}`}
        onClick={() => run(async () => done(await call<Learned>("DELETE", "/performance", target)))}>Apagar</Button>}
    </div>
    {noted && <p className="text-sm text-soft">Anotado em {day(noted.noted_on)}.</p>}
    <Fault text={error} />
  </form>;
}
