import { useState } from "react";
import { call, useAction, useApi, type Layout, type Project, type Settings, type Style } from "../api";
import { Button, Choice, Fault, FIELD, LAYOUTS, Loading, Panel, Plays, STYLES, styleSample } from "../ui";

export const MODELS: Record<string, string> = {
  opus: "Opus, o mais rigoroso", sonnet: "Sonnet, mais econômico", haiku: "Haiku, o mais rápido",
};

export function NewProject() {
  const settings = useApi<Settings>("/settings");
  if (!settings.data) return settings.error ? <Fault text={settings.error} /> : <Loading />;
  return <Form settings={settings.data} />;
}

function Form({ settings }: { settings: Settings }) {
  const [source, setSource] = useState("");
  const [basis, setBasis] = useState<"own" | "authorized" | "">("");
  const [note, setNote] = useState("");
  const [language, setLanguage] = useState("");
  const [model, setModel] = useState(settings.ai_model);
  const [budget, setBudget] = useState(String(settings.ai_budget_usd));
  const [style, setStyle] = useState<Style>("pulo");
  const [layout, setLayout] = useState<Layout>("auto");
  const [plays, setPlays] = useState(false);
  const pick = useAction();
  const { busy, error, run } = useAction();
  return <form className="space-y-6" onSubmit={(event) => {
    event.preventDefault();
    void run(async () => {
      const project = await call<Project>("POST", "/projects", {
        source, rights: { basis, note }, language: language || null,
        selection: { model, budget_usd: Number(budget.replace(",", ".")), style, layout, plays },
      });
      location.hash = `#/projeto/${project.id}`;
    });
  }}>
    <h1 className="text-2xl font-bold">Novo projeto</h1>
    <Panel title="Vídeo" note="Escolha um arquivo ou cole um link do Google Drive, do Dropbox ou direto do arquivo. No Drive e no Dropbox, compartilhe com “qualquer pessoa com o link”.">
      <label htmlFor="source" className="mb-1 block">Arquivo ou link do vídeo</label>
      <div className="flex gap-2">
        <input id="source" required value={source} onChange={(e) => setSource(e.target.value)}
          placeholder="C:\Vídeos\entrevista.mp4" className={FIELD} />
        <Button className="shrink-0" disabled={pick.busy} onClick={() => pick.run(async () => {
          const { path } = await call<{ path: string | null }>("POST", "/pick-file");
          if (path) setSource(path);
        })}>{pick.busy ? "Janela aberta…" : "Escolher arquivo"}</Button>
      </div>
      <div className="mt-3"><Fault text={pick.error} /></div>
    </Panel>
    <Panel title="Direitos sobre o vídeo" note="Fica registrado no projeto. Sem isto, nada é processado.">
      <fieldset className="space-y-3">
        <legend className="sr-only">Direitos</legend>
        {(["own", "authorized"] as const).map((id) => <label key={id} className="flex gap-3">
          <input type="radio" name="rights" required checked={basis === id} onChange={() => setBasis(id)} className="mt-1 accent-accent" />
          {settings.rights[id]}</label>)}
        {basis === "authorized" && <div>
          <label htmlFor="note" className="mb-1 block">Quem autorizou e onde está o registro</label>
          <input id="note" required value={note} onChange={(e) => setNote(e.target.value)}
            placeholder="Nome, e-mail de 10/12, contrato na pasta X" className={FIELD} />
        </div>}
      </fieldset>
    </Panel>
    <Panel title="Como cortar">
      <div className="grid gap-5 sm:grid-cols-3">
        <label>Idioma da fala
          <select value={language} onChange={(e) => setLanguage(e.target.value)} className={`${FIELD} mt-1`}>
            <option value="">Descobrir sozinho</option><option value="pt">Português</option>
            <option value="en">Inglês</option><option value="es">Espanhol</option>
          </select></label>
        <label>Modelo da IA
          <select value={model} onChange={(e) => setModel(e.target.value)} className={`${FIELD} mt-1`}>
            {settings.ai_models.map((id) => <option key={id} value={id}>{MODELS[id] ?? id}</option>)}
          </select></label>
        <label>Teto de uso, em US$
          <input inputMode="decimal" required value={budget} onChange={(e) => setBudget(e.target.value)} className={`${FIELD} mt-1`} />
        </label>
      </div>
      <p className="mt-2 text-sm text-soft">Usa a sua conta do Claude. O valor é o equivalente em preço de API, não uma cobrança.
        Vídeo em outro idioma sai com legenda em português.</p>
      <div className="mt-6 space-y-6">
        <Plays value={plays} onChange={setPlays} />
        <Choice name="style" legend="Legenda" value={style} options={STYLES} picture={styleSample} onChange={setStyle} />
        <Choice name="layout" legend="Enquadramento" value={layout} options={LAYOUTS} onChange={setLayout} />
      </div>
    </Panel>
    <Fault text={error} />
    <Button type="submit" look="main" disabled={busy}>{busy ? "Criando…" : "Encontrar cortes"}</Button>
  </form>;
}
