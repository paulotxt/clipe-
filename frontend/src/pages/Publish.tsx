import { useEffect, useState } from "react";
import { call, localInput, moment, useAction, useApi, type Clip, type Privacy, type PublishDraft } from "../api";
import { Button, Choice, Copy, Fault, FIELD, Loading, Panel } from "../ui";
import { Manual } from "./Manual";
import { POST } from "./Ready";

const PRIVACY: [Privacy, string, string][] = [
  ["private", "Privado", "Só você vê. Dá para mudar depois no YouTube Studio"],
  ["unlisted", "Não listado", "Só quem tem o link vê"],
  ["public", "Público", "Aparece para todos assim que o YouTube processar"],
];
const QUESTIONS = [
  ["made_for_kids", "É feito para crianças?", "A lei exige a resposta. Sim desliga comentários e outros recursos."],
  ["synthetic", "Tem conteúdo alterado ou gerado por IA que parece real?", "Corte, legenda e ajuste de cor não contam."],
  ["paid_promotion", "Tem promoção paga?", "Patrocínio, produto recebido ou propaganda dentro do vídeo."],
] as const;
type Answers = Partial<Record<(typeof QUESTIONS)[number][0], boolean>>;

/** Última conferência: daqui para a frente, o vídeo sai do computador. */
export function Publish({ id }: { id: string }) {
  const draft = useApi<PublishDraft>(`/clips/${id}/publish`);
  const clip = useApi<Clip>(`/clips/${id}`);
  const { busy, error, run } = useAction();
  const [request] = useState(() => crypto.randomUUID()); // O mesmo em cliques repetidos: um envio só.
  const [privacy, setPrivacy] = useState<Privacy>("private");
  const [schedule, setSchedule] = useState(false);
  const [when, setWhen] = useState("");
  const [answers, setAnswers] = useState<Answers>({});
  const [done, setDone] = useState(false);
  const data = draft.data;
  const planned = data?.connected ? data.planned_at : null;
  useEffect(() => { // O dia do cronograma já vem preenchido. Enviar continua sendo com o usuário.
    if (planned && new Date(planned) > new Date()) { setSchedule(true); setWhen(localInput(planned)); }
  }, [planned]);
  if (!data) return draft.error ? <Fault text={draft.error} /> : <Loading />;
  const timed = privacy === "private" && schedule;
  const missing = QUESTIONS.some(([key]) => answers[key] === undefined) || (timed && !when);
  const send = () => run(async () => {
    await call("POST", `/clips/${id}/publish`, {
      request_id: request, version_id: data.version_id, final_sha256: data.final_sha256, texts_sha256: data.texts_sha256,
      channel_id: data.channel?.channel_id, privacy, publish_at: timed ? new Date(when).toISOString() : null, ...answers,
    });
    setDone(true);
    location.hash = "#/publicacoes";
  });
  return <>
    <a href="#/publicacoes" className="text-accent underline">Voltar às publicações</a>
    <h1 className="text-2xl font-bold">Postar no YouTube</h1>
    {data.problem ? <>
      <Fault text={data.problem} />
      <p><a href={`#/corte/${id}`} className="text-accent underline">Abrir a revisão</a></p>
    </> : !data.connected ? <>
      <p className="text-soft">Postagem manual: quem envia é você, no site do YouTube. O Clipper deixa tudo pronto, mas não envia nada.
        Para ele enviar e agendar por você, <a href="#/contas" className="text-accent underline">conecte o YouTube em Contas</a>.</p>
      {data.already_sent && <p role="status" className="text-warn">O Clipper já enviou este vídeo ao YouTube. Postar de novo cria uma cópia. Veja em Publicações.</p>}
      <Manual platform="youtube" name="YouTube" clip={clip.data} clipError={clip.error} draft={data} reload={draft.reload}
        change={(next) => draft.setData({ ...data, ...next })}
        texts={<>
          <div className="space-y-2"><p className="text-sm text-soft">Título</p><p className="break-words">{data.title}</p>
            <Copy text={data.title} label="Copiar título" /></div>
          <div className="space-y-2"><p className="text-sm text-soft">Descrição, já com as hashtags</p>
            <p className="whitespace-pre-line break-words">{data.description || "Vazia"}</p>
            <Copy text={data.description} label="Copiar descrição" /></div>
        </>}
        site={<>
          <p><a href="https://www.youtube.com/upload" target="_blank" rel="noreferrer" className={POST}>Abrir o envio do YouTube</a> <span className="ml-2 text-soft">Abre em outra janela e pede seu login</span></p>
          <p>Escolha o arquivo do passo 1 e cole os textos do passo 2. Antes de publicar, confira lá:</p>
          <ul className="list-disc space-y-2 pl-5">
            <li><strong>Público infantil.</strong> O YouTube exige dizer se o vídeo é feito para crianças.</li>
            <li><strong>Conteúdo alterado.</strong> Marque se há algo gerado ou alterado por IA que parece real. Corte e legenda não contam.</li>
            <li><strong>Visibilidade.</strong> Privado, não listado ou público. Para sair sozinho em outro dia, use Programar.</li>
          </ul>
        </>} />
    </> : data.already_sent && !busy && !done ? <p role="status" className="text-warn">Este vídeo já foi enviado a este canal. Veja em Publicações. Para mudar algo nele, use o YouTube Studio.</p>
    : <div className="grid items-start gap-6 md:grid-cols-[18rem_1fr]">
      {clip.data?.final_url && <video src={clip.data.final_url} controls preload="metadata" aria-label="Vídeo final que será enviado"
        className="aspect-9/16 w-full max-w-72 rounded-xl bg-black" />}
      <div className="min-w-0 space-y-6">
        <Panel title="O que vai para o YouTube" note="Para mudar os textos, volte à revisão. A mudança pede nova aprovação.">
          <dl className="space-y-3">
            <div><dt className="text-sm text-soft">Canal</dt><dd className="font-semibold">{data.channel!.title} <span className="font-normal text-soft">{data.channel!.handle}</span></dd></div>
            <div><dt className="text-sm text-soft">Título</dt><dd className="break-words">{data.title}</dd></div>
            <div><dt className="text-sm text-soft">Descrição</dt><dd className="whitespace-pre-line break-words">{data.description || "Vazia"}</dd></div>
          </dl>
        </Panel>
        <Panel>
          <div className="space-y-6">
            <Choice name="privacidade" legend="Quem pode ver" value={privacy} options={PRIVACY} onChange={setPrivacy} />
            {privacy === "private" && <div className="space-y-3">
              <label className="flex items-center gap-3"><input type="checkbox" checked={schedule} onChange={(e) => setSchedule(e.target.checked)} className="accent-accent" />
                Agendar para ficar público sozinho</label>
              {schedule && <label className="block max-w-72">Dia e hora, no horário deste computador
                <input type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} className={`${FIELD} mt-1 scheme-dark`} /></label>}
            </div>}
            {QUESTIONS.map(([key, title, note]) => <fieldset key={key}>
              <legend className="font-semibold">{title}</legend>
              <p className="text-sm text-soft">{note}</p>
              <div className="mt-2 flex gap-6">{([["Não", false], ["Sim", true]] as const).map(([name, value]) =>
                <label key={name} className="flex items-center gap-2"><input type="radio" name={key} checked={answers[key] === value}
                  onChange={() => setAnswers({ ...answers, [key]: value })} className="accent-accent" />{name}</label>)}</div>
            </fieldset>)}
          </div>
        </Panel>
        {data.marked_at && <p role="status" className="text-warn">Você marcou este vídeo como postado à mão em {moment(data.marked_at)}. Enviar agora pode criar uma cópia.</p>}
        <Fault text={error} />
        <div className="space-y-2">
          <Button look="main" disabled={busy || done || missing} onClick={send}>
            {busy ? "Conferindo o vídeo…" : timed ? "Enviar e agendar" : privacy === "public" ? "Publicar para todos" : privacy === "unlisted" ? "Enviar como não listado" : "Enviar como privado"}</Button>
          <p className="text-sm text-soft">{missing ? "Responda às perguntas acima para enviar."
            : timed ? `O vídeo sobe agora, privado, e fica público em ${moment(when)}.` : `O vídeo vai para o canal ${data.channel!.title}.`}</p>
        </div>
      </div>
    </div>}
  </>;
}
