import { useState } from "react";
import { call, moment, money, useAction, useApi, weight, type Backup, type Settings, type Storage, type YouTube } from "../api";
import { Button, ClaudeStatus, Fault, Loading, Panel } from "../ui";
import { MODELS } from "./NewProject";

export function Accounts() {
  const { data, error, reload } = useApi<{ youtube: YouTube; tiktok: { state: string } }>("/accounts");
  return <>
    <h1 className="text-2xl font-bold">Contas</h1>
    <Fault text={error} />
    {!data ? !error && <Loading /> : <div className="grid items-start gap-5 sm:grid-cols-2">
      <YouTubePanel account={data.youtube} reload={reload} />
      <Panel title="TikTok">
        <div className="space-y-4">
          <p className="font-semibold">Postagem manual</p>
          <p>O Clipper prepara o vídeo e o texto, e você posta no TikTok. Comece por Publicações, em “Postar no TikTok”.</p>
          <p className="text-soft">Envio automático indisponível: para postar em público, o TikTok exige um programa aprovado por ele, e as regras não aceitam os de uso pessoal. Por isso não há conta para conectar aqui.</p>
        </div>
      </Panel>
    </div>}
  </>;
}

const STATE = {
  not_configured: ["Não configurado", "text-warn"], disconnected: ["Desconectado", "text-soft"],
  connected: ["Conectado", "text-good"], reconnect: ["Conecte de novo", "text-warn"],
};

function YouTubePanel({ account, reload }: { account: YouTube; reload: () => void }) {
  const { busy, error, run } = useAction();
  const [note, setNote] = useState("");
  const [name, look] = STATE[account.state];
  const { channel, usage } = account;
  const choose = () => run(async () => { await call("POST", "/accounts/youtube/credentials"); reload(); });
  const connect = () => run(async () => { location.href = (await call<{ url: string }>("POST", "/accounts/youtube/connect")).url; });
  const disconnect = () => run(async () => {
    if (!confirm("Desconectar o YouTube? Os vídeos já enviados continuam lá.")) return;
    const { revoked } = await call<{ revoked: boolean }>("POST", "/accounts/youtube/disconnect");
    setNote(revoked ? "Desconectado, e o acesso foi cancelado no Google."
      : "Desconectado aqui, mas o Google não confirmou o cancelamento. Remova o Clipper em myaccount.google.com/permissions.");
    reload();
  });
  return <Panel title="YouTube">
    <div className="space-y-4">
      <p className={`font-semibold ${look}`}>{name}</p>
      <Fault text={error || account.error} />
      {note && <p role="status" className="text-soft">{note}</p>}
      {channel && <p>Canal <strong>{channel.title}</strong> {channel.handle && <span className="text-soft">{channel.handle}</span>}</p>}
      {account.state === "not_configured" && <>
        <p className="text-soft">Crie a credencial no Google uma vez, seguindo o guia em docs/SETUP.md, e escolha aqui o arquivo baixado. Ele é copiado para o arquivo .env deste computador e não aparece na tela.</p>
        <Button look="main" disabled={busy} onClick={choose}>Escolher arquivo do Google</Button></>}
      {account.state === "reconnect" && <p className="text-soft">O acesso venceu ou foi retirado. Nada é enviado até você conectar de novo.</p>}
      <div className="flex flex-wrap gap-2">
        {(account.state === "disconnected" || account.state === "reconnect") &&
          <Button look="main" disabled={busy} onClick={connect}>{account.state === "reconnect" ? "Conectar de novo" : "Conectar"}</Button>}
        {account.state === "disconnected" && <Button disabled={busy} onClick={choose}>Trocar credencial</Button>}
        {channel && <Button look="danger" disabled={busy} onClick={disconnect}>Desconectar</Button>}
      </div>
      {account.state !== "not_configured" && <p className="text-sm text-soft">Usado hoje pelo Clipper: {usage.uploads} de {usage.uploads_limit} envios
        e {usage.units} de {usage.units_limit.toLocaleString("pt-BR")} consultas. O limite é do projeto no Google.</p>}
    </div>
  </Panel>;
}

export function Preferences({ workerOn }: { workerOn: boolean }) {
  const { data, error } = useApi<Settings>("/settings");
  return <>
    <h1 className="text-2xl font-bold">Configurações</h1>
    <Fault text={error} />
    {!data ? !error && <Loading /> : <Panel title="Em uso" note="Só para consulta. O modelo, o teto e o estilo mudam em cada projeto novo.">
      <dl className="grid gap-x-8 gap-y-3 sm:grid-cols-[auto_1fr]">
        {([["Pasta dos projetos", data.data_dir], ["Processamento", workerOn ? "Ligado" : "Desligado"],
          ["IA", `Sua conta do Claude. Padrão: ${MODELS[data.ai_model] ?? data.ai_model}`],
          ["Teto por análise", `Equivalente a US$ ${money(data.ai_budget_usd)}`],
          ["Transcrição", `Neste computador, modelo ${data.whisper_model}`]] as const).map(([name, value]) =>
          <div key={name} className="contents"><dt className="text-soft">{name}</dt><dd className="break-all">{value}</dd></div>)}
        <div className="contents"><dt className="text-soft">Acesso à IA</dt><dd><ClaudeStatus /></dd></div>
      </dl>
    </Panel>}
    <Care />
  </>;
}

const files = (count: number) => (count === 1 ? "1 item" : `${count} itens`);

function Care() {
  const { data, error, reload } = useApi<Storage>("/storage");
  const clean = useAction();
  const save = useAction();
  const [note, setNote] = useState("");
  const [saved, setSaved] = useState("");
  if (!data) return error ? <Fault text={error} /> : <Loading />;
  const { cleanable, backup } = data;
  const erase = () => {
    const list = cleanable.groups.map((g) => `${g.name}: ${files(g.count)}, ${weight(g.bytes)}`).join("\n");
    if (!confirm(`Apagar de vez ${weight(cleanable.bytes)}?\n\n${list}\n\nNão vai para a Lixeira. Os vídeos de origem não são tocados.`)) return;
    void clean.run(async () => {
      try {
        const { freed, skipped } = await call<{ freed: number; skipped: number }>("POST", "/storage/clean", { token: cleanable.token });
        setNote(`${weight(freed)} liberados.${skipped ? ` ${files(skipped)} em uso ficou para depois: feche o vídeo e limpe de novo.` : ""}`);
      } finally { await reload(); }
    });
  };
  return <>
    <Fault text={error} />
    <Panel title="Espaço em disco" note={`O Clipper ocupa ${weight(data.total)}. Livre no disco: ${weight(data.free)}. Para apagar um projeto inteiro, abra o projeto.`}>
      <div className="space-y-5">
        {data.projects.length > 0 && <ul className="divide-y divide-line">
          {data.projects.map((project) => <li key={project.id} className="flex justify-between gap-6 py-2">
            <a href={`#/projeto/${project.id}`} className="min-w-0 truncate text-accent underline">{project.name}</a>
            <span className="shrink-0">{weight(project.bytes)}</span></li>)}
        </ul>}
        <div>
          <h3 className="font-semibold">Pastas do programa</h3>
          <ul className="mt-2 space-y-1 text-soft">{data.folders.map((item) => <li key={item.folder} className="flex justify-between gap-6">
            <span>{item.name} <span className="text-sm">({item.folder})</span></span><span className="shrink-0">{weight(item.bytes)}</span></li>)}</ul>
        </div>
        {cleanable.groups.length > 0
          ? <div className="space-y-3">
            <h3 className="font-semibold">Dá para limpar {weight(cleanable.bytes)}</h3>
            <ul className="text-soft">{cleanable.groups.map((group) =>
              <li key={group.name}>{group.name}: {files(group.count)}, {weight(group.bytes)}</li>)}</ul>
            <Button look="danger" disabled={clean.busy} onClick={erase}>Limpar</Button>
          </div>
          : <p className="text-soft">Nada sobrando para limpar agora.</p>}
        <p role="status" className="text-good empty:hidden">{note}</p>
        <Fault text={clean.error} />
      </div>
    </Panel>
    <Panel title="Cópia de segurança" note="Guarda projetos, textos, aprovações, envios, números e transcrições. Não inclui os vídeos.">
      <div className="space-y-4">
        <p>{backup.last ? `Última cópia automática: ${moment(backup.last)}.` : "Ainda não há cópia automática."} O Clipper faz uma por dia, ao abrir, e guarda as 10 últimas.</p>
        <p className="break-all text-sm text-soft">Pasta: {backup.folder}</p>
        <SecondCopy second={backup.second} reload={reload} />
        <Button disabled={save.busy} onClick={() => save.run(async () => {
          setSaved("");
          const { path } = await call<{ path: string | null }>("POST", "/backup");
          if (path) setSaved(path);
        })}>{save.busy ? "Janela aberta…" : "Salvar cópia em outra pasta"}</Button>
        <p role="status" className="break-all text-good empty:hidden">{saved && `Cópia salva em ${saved}`}</p>
        <Fault text={save.error} />
      </div>
    </Panel>
  </>;
}

function SecondCopy({ second, reload }: { second: Backup["second"]; reload: () => Promise<void> }) {
  const { busy, error, run } = useAction();
  const choose = () => run(async () => { await call("POST", "/backup/second"); await reload(); });
  const stop = () => run(async () => {
    if (!confirm("Parar a segunda cópia diária? As cópias já feitas ficam na pasta.")) return;
    await call("DELETE", "/backup/second");
    await reload();
  });
  return <div className="space-y-3 rounded-lg border border-line p-4">
    <h3 className="font-semibold">Segunda cópia diária</h3>
    {second ? <>
      <p className="break-all">Pasta: {second.folder}</p>
      <p className="text-soft">{second.last ? `Última: ${moment(second.last)}.` : "Ainda sem cópia."} Também uma por dia, ao abrir, com as 10 últimas.</p>
      {second.error && <p role="status" className="break-words text-warn">{second.error}</p>}
    </> : <p className="text-soft">A cópia acima fica neste mesmo disco. Para se proteger de um defeito nele, escolha uma pasta em um HD externo.</p>}
    <div className="flex flex-wrap gap-2">
      <Button disabled={busy} onClick={choose}>{busy ? "Aguarde…" : second ? "Trocar pasta" : "Escolher segunda pasta"}</Button>
      {second && <Button disabled={busy} onClick={stop}>Parar</Button>}
    </div>
    <Fault text={error} />
  </div>;
}
