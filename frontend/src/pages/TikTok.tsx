import { call, moment, useAction, useApi, type Clip, type TikTokDraft } from "../api";
import { Button, Copy, Fault, Loading, Panel } from "../ui";
import { FinalVideo } from "./Ready";

const LINK = "text-accent underline";

/** Passo a passo da postagem à mão. O Clipper não envia nem confere nada no TikTok. */
export function TikTok({ id }: { id: string }) {
  const { data, error, setData } = useApi<TikTokDraft>(`/clips/${id}/tiktok`);
  const { data: clip, error: clipError } = useApi<Clip>(`/clips/${id}`);
  const action = useAction();
  if (!data) return error ? <Fault text={error} /> : <Loading />;
  const mark = (posted: boolean, final_sha256 = data.final_sha256) => action.run(async () => {
    setData(await call<TikTokDraft>("POST", `/clips/${id}/tiktok`, { final_sha256, posted }));
  });
  return <>
    <a href="#/publicacoes" className={LINK}>Voltar às publicações</a>
    <h1 className="text-2xl font-bold">Postar no TikTok</h1>
    <p className="text-soft">Postagem manual: quem envia é você, no site ou no app do TikTok. O Clipper deixa tudo pronto, mas não envia nada.</p>
    {data.problem ? <>
      <Fault text={data.problem} />
      <p><a href={`#/corte/${id}`} className={LINK}>Abrir a revisão</a></p>
    </> : <div className="grid items-start gap-6 md:grid-cols-[18rem_1fr]">
      {clip?.final_url && <video src={clip.final_url} controls preload="metadata" aria-label="Vídeo final para postar"
        className="aspect-9/16 w-full max-w-72 rounded-xl bg-black" />}
      <div className="min-w-0 space-y-6">
        {data.older && <div className="space-y-2">
          <p role="status" className="text-warn">Você marcou outra versão deste corte como postada em {moment(data.older.marked_at)}. Se ela está no seu perfil, postar esta cria um segundo vídeo.</p>
          <Button disabled={action.busy} onClick={() => mark(false, data.older!.final_sha256)}>Marquei por engano</Button></div>}
        <Panel title="1. Pegue o vídeo">{clip?.final_url ? <FinalVideo clip={clip} /> : clipError ? <Fault text={clipError} /> : <Loading />}</Panel>
        <Panel title="2. Copie o texto" note="Para mudar, volte à revisão. A mudança pede nova aprovação.">
          <div className="space-y-4">
            <p className="whitespace-pre-line break-words">{data.text || "Vazio"}</p>
            {data.warnings.map((text) => <p key={text} className="text-warn">{text}</p>)}
            <Copy text={data.text} label="Copiar texto" />
          </div>
        </Panel>
        <Panel title="3. Poste no TikTok">
          <div className="space-y-4">
            <p><a href="https://www.tiktok.com/tiktokstudio/upload" target="_blank" rel="noreferrer" className={LINK}>Abrir o envio do TikTok</a> <span className="text-soft">(pede seu login)</span></p>
            <p>Antes de publicar, confira lá:</p>
            <ul className="list-disc space-y-2 pl-5">
              <li><strong>Quem pode ver.</strong> O TikTok repete a escolha da sua postagem anterior.</li>
              <li><strong>Conteúdo gerado por IA.</strong> O rótulo é obrigatório se imagem, voz ou vídeo realista foi criado ou bem alterado por IA. Pelo que a ajuda do TikTok descreve, só cortar e legendar não entra nisso.</li>
              <li><strong>Conteúdo comercial.</strong> Ligue a divulgação se o vídeo promove marca, produto ou serviço, inclusive o seu.</li>
              <li><strong>Agendar.</strong> Só no site, para conta empresarial ou com mais de 10 mil seguidores, de 15 minutos a 10 dias antes.</li>
            </ul>
          </div>
        </Panel>
        <Panel title="4. Anote aqui" note="Serve para você não postar o mesmo vídeo duas vezes. É só uma anotação: o Clipper não confere no TikTok.">
          <div className="flex flex-wrap items-center gap-4" aria-live="polite">
            {data.marked_at ? <>
              <span className="text-good">Você marcou como postado em {moment(data.marked_at)}</span>
              <Button disabled={action.busy} onClick={() => mark(false)}>Desfazer</Button></>
              : <Button look="main" disabled={action.busy} onClick={() => mark(true)}>Já postei</Button>}
          </div>
          <div className="mt-3 empty:hidden"><Fault text={action.error} /></div>
        </Panel>
      </div>
    </div>}
  </>;
}
