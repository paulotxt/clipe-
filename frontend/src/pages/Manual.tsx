import { useState, type ReactNode } from "react";
import { call, localInput, moment, useAction, type Clip, type Network, type PostDraft, type Schedule } from "../api";
import { Button, Fault, FIELD, Loading, Panel } from "../ui";
import { FinalVideo } from "./Ready";

/** Dia e hora em que o usuário pretende postar. Só um lembrete. */
export function PlanField({ clip_id, platform, planned_at, title, after }: {
  clip_id: string; platform: Network; planned_at: string | null; title?: string; after: (data: Schedule) => void;
}) {
  const [when, setWhen] = useState<string | null>(null);
  const { busy, error, run } = useAction();
  const save = (value: string | null) => run(async () => {
    after(await call<Schedule>("POST", "/schedule", [{ clip_id, platform, planned_at: value }]));
    setWhen(null);
  });
  const shown = when ?? (planned_at ? localInput(planned_at) : "");
  return <div className="space-y-3">
    <div className="flex flex-wrap items-end gap-3">
      <input type="datetime-local" aria-label={`Dia e hora${title ? `: ${title}` : ""}`} value={shown}
        onChange={(e) => setWhen(e.target.value)} className={`${FIELD} max-w-60 scheme-dark`} />
      {when !== null && <Button disabled={busy || !when} onClick={() => save(new Date(when).toISOString())}>Guardar data</Button>}
      {planned_at && when === null && <Button disabled={busy} onClick={() => save(null)}>Tirar do cronograma</Button>}
    </div>
    <Fault text={error} />
  </div>;
}

/** Passo a passo da postagem à mão, igual nas duas redes. O Clipper não envia nem confere nada. */
export function Manual({ platform, name, clip, clipError, draft, change, reload, texts, site }: {
  platform: Network; name: string; clip: Clip | null; clipError: string; draft: PostDraft;
  change: (draft: PostDraft) => void; reload: () => void; texts: ReactNode; site: ReactNode;
}) {
  const action = useAction();
  const mark = (posted: boolean, final_sha256 = draft.final_sha256) => action.run(async () => {
    change(await call<PostDraft>("POST", `/clips/${draft.clip_id}/${platform}`, { final_sha256, posted }));
  });
  return <div className="grid items-start gap-6 md:grid-cols-[18rem_1fr]">
    {clip?.final_url && <video src={clip.final_url} controls preload="metadata" aria-label="Vídeo final para postar"
      className="aspect-9/16 w-full max-w-72 rounded-xl bg-black" />}
    <div className="min-w-0 space-y-6">
      {draft.older && <div className="space-y-2">
        <p role="status" className="text-warn">Você marcou outra versão deste corte como postada em {moment(draft.older.marked_at)}. Se ela está no seu perfil, postar esta cria um segundo vídeo.</p>
        <Button disabled={action.busy} onClick={() => mark(false, draft.older!.final_sha256)}>Marquei por engano</Button></div>}
      <Panel title="1. Pegue o vídeo">{clip?.final_url ? <FinalVideo clip={clip} /> : clipError ? <Fault text={clipError} /> : <Loading />}</Panel>
      <Panel title="2. Copie os textos" note="Para mudar, volte à revisão. A mudança pede nova aprovação.">
        <div className="space-y-4">{texts}</div>
      </Panel>
      <Panel title={`3. Poste no ${name}`}><div className="space-y-4">{site}</div></Panel>
      <Panel title="4. Anote aqui" note={`Serve para você não postar o mesmo vídeo duas vezes. É só uma anotação: o Clipper não confere no ${name}.`}>
        <div className="flex flex-wrap items-center gap-4" aria-live="polite">
          {draft.marked_at ? <>
            <span className="text-good">Você marcou como postado em {moment(draft.marked_at)}</span>
            <Button disabled={action.busy} onClick={() => mark(false)}>Desfazer</Button></>
            : <Button look="main" disabled={action.busy} onClick={() => mark(true)}>Já postei</Button>}
        </div>
        <div className="mt-3 empty:hidden"><Fault text={action.error} /></div>
      </Panel>
      {!draft.marked_at && <Panel title="Vai postar outro dia?" note="Guarde o dia no Cronograma. É um lembrete: na hora, quem posta é você.">
        <PlanField clip_id={draft.clip_id} platform={platform} planned_at={draft.planned_at} after={reload} />
      </Panel>}
    </div>
  </div>;
}
