import { useApi, type Clip, type TikTokDraft } from "../api";
import { Copy, Fault, Loading } from "../ui";
import { Manual } from "./Manual";
import { POST } from "./Ready";

const LINK = "text-accent underline";

export function TikTok({ id }: { id: string }) {
  const { data, error, reload, setData } = useApi<TikTokDraft>(`/clips/${id}/tiktok`);
  const clip = useApi<Clip>(`/clips/${id}`);
  if (!data) return error ? <Fault text={error} /> : <Loading />;
  return <>
    <a href="#/publicacoes" className={LINK}>Voltar às publicações</a>
    <h1 className="text-2xl font-bold">Postar no TikTok</h1>
    <p className="text-soft">Postagem manual: quem envia é você, no site ou no app do TikTok. O Clipper deixa tudo pronto, mas não envia nada.</p>
    {data.problem ? <>
      <Fault text={data.problem} />
      <p><a href={`#/corte/${id}`} className={LINK}>Abrir a revisão</a></p>
    </> : <Manual platform="tiktok" name="TikTok" clip={clip.data} clipError={clip.error} draft={data} reload={reload}
      change={(next) => setData({ ...data, ...next })}
      texts={<>
        <p className="whitespace-pre-line break-words">{data.text || "Vazio"}</p>
        {data.warnings.map((text) => <p key={text} className="text-warn">{text}</p>)}
        <Copy text={data.text} label="Copiar texto" />
      </>}
      site={<>
        <p><a href="https://www.tiktok.com/tiktokstudio/upload" target="_blank" rel="noreferrer" className={POST}>Abrir o envio do TikTok</a> <span className="ml-2 text-soft">Abre em outra janela e pede seu login</span></p>
        <p>Antes de publicar, confira lá:</p>
        <ul className="list-disc space-y-2 pl-5">
          <li><strong>Quem pode ver.</strong> O TikTok repete a escolha da sua postagem anterior.</li>
          <li><strong>Conteúdo gerado por IA.</strong> O rótulo é obrigatório se imagem, voz ou vídeo realista foi criado ou bem alterado por IA. Pelo que a ajuda do TikTok descreve, só cortar e legendar não entra nisso.</li>
          <li><strong>Conteúdo comercial.</strong> Ligue a divulgação se o vídeo promove marca, produto ou serviço, inclusive o seu.</li>
          <li><strong>Agendar.</strong> Só no site, para conta empresarial ou com mais de 10 mil seguidores, de 15 minutos a 10 dias antes.</li>
        </ul>
      </>} />}
  </>;
}
