import { useCallback, useEffect, useRef, useState } from "react";

export type Job = {
  id: string; kind: "transcribe" | "select" | "render"; stage: string | null; progress: number;
  status: "queued" | "running" | "done" | "failed" | "cancelled"; message: string | null;
  error_code: string | null; cancel_requested: boolean;
  ai: { model: string; budget_usd: number; estimate_usd: number | null; spent_usd_estimate: number } | null;
};
export type Counts = Record<"total" | "ready" | "approved" | "exported" | "rejected" | "draft", number>;
export type Project = {
  id: string; name: string; source_kind: "file" | "url"; source_ref: string; created_at: string; duration: number | null;
  rights: { basis: string; note: string; text: string }; job: Job | null; clips: Counts;
  transcript: { language: string | null; word_count: number } | null;
};
export type Layout = "auto" | "center" | "blur" | "camera";
export type Style = "cascata" | "limpo" | "destaque" | "caixa" | "karaoke" | "palavra" | "etiqueta" | "neon"
  | "impacto" | "pulo" | "pilula" | "marcador" | "editorial" | "sem";
export type Status = "draft" | "ready" | "approved" | "exported" | "rejected";
export type Texts = {
  youtube: { title: string; description: string; hashtags: string[] };
  tiktok: { caption: string; hashtags: string[] };
};
export type Clip = {
  id: string; project_id: string; position: number; kind: string; title: string; hook: string;
  reason: string; risks: string; scores: Record<string, number>; start: number; end: number;
  layout: Layout; style: Style; status: Status; preview_outdated: boolean; approval_fell: boolean;
  platform: { name: string; why: string }; texts: Texts; texts_sha256: string;
  version: {
    id: string; number: number; seconds: number; preview_sha256: string | null;
    preview_url: string | null; warnings: string[];
  } | null;
  youtube_description: string; tiktok_text: string; final_url: string | null; project_name?: string;
  tiktok_marked_at?: string | null; tiktok_older_marked_at?: string | null;
};
export type Caption = {
  id: number; text: string; strong: string; pending: boolean; heard: string; at: number | null;
  words: { id: number; text: string; cut: boolean; hint: boolean }[];
};
export type Around = { id: number; text: string; start: number; end: number; inside: boolean };
export type Detail = Clip & { captions: Caption[]; around: Around[] };
export type Settings = {
  data_dir: string; ai_models: string[]; ai_model: string; ai_budget_usd: number;
  whisper_model: string; rights: Record<"own" | "authorized", string>;
};
export type Channel = { channel_id: string; title: string; handle: string };
export type YouTube = {
  state: "not_configured" | "disconnected" | "connected" | "reconnect"; channel: Channel | null; error: string;
  usage: { uploads: number; uploads_limit: number; units: number; units_limit: number };
};
export type PublishDraft = {
  clip_id: string; problem: string; already_sent: boolean; version_id: string | null; final_sha256: string | null;
  texts_sha256: string; title: string; description: string; channel: Channel | null;
};
export type TikTokDraft = {
  clip_id: string; problem: string; final_sha256: string | null; text: string; warnings: string[];
  marked_at: string | null; older: { final_sha256: string; marked_at: string } | null;
};
export type Privacy = "private" | "unlisted" | "public";
export type Publication = {
  id: string; clip_id: string; channel_title: string; title: string; privacy: Privacy;
  publish_at: string | null; created_at: string; finished_at: string | null; message: string;
  status: "pending" | "sending" | "processing" | "sent" | "failed" | "cancelled" | "uncertain" | "removed";
  remote_privacy: Privacy | null; progress: number; cancel_requested: boolean; url: string | null; final_sha256: string;
};

export type Network = "youtube" | "tiktok";
export type Result = { posted_on: string; views: number; noted_on: string };
export type Post = {
  final_sha256: string; title: string; project_name: string; kind: string; style: Style; seconds: number;
  suggested_on: Record<Network, string | null>; results: Record<Network, Result | null>;
};
export type Learned = {
  posts: Post[];
  platforms: {
    platform: Network; name: string; noted: number; used: number; needed: number; min_days: number;
    tips: { feature: string; group: string; median: number; count: number; others_median: number; others_count: number; date: string }[];
  }[];
  references: {
    path: string; problems: string[];
    items: { dica: string; rede: string; fonte: string; link: string; data: string; outdated: boolean }[];
  };
};
export type Storage = {
  free: number; total: number; projects: { id: string; name: string; bytes: number }[];
  cleanable: { bytes: number; token: string; groups: { name: string; count: number; bytes: number }[] };
  backup: { folder: string; last: string | null };
};

export async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: body === undefined ? {} : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new Error("O Clipper está desligado. Abra de novo pelo arquivo “Abrir Clipper”.");
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error(data?.error?.message ?? "Algo inesperado falhou. Tente de novo.");
  return data as T;
}

export const active = (job: Job | null | undefined) =>
  job?.status === "queued" || job?.status === "running";

/** Busca e repete a cada `every` ms (0: uma vez só). Mantém o último dado se uma busca falhar. */
export function useApi<T>(path: string, every: number | ((data: T) => number) = 0) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const interval = useRef(every);
  interval.current = every;
  const turn = useRef(0);
  const load = useCallback(async () => {
    const mine = ++turn.current;
    try {
      const found = await call<T>("GET", path);
      if (mine === turn.current) { setData(found); setError(""); }
    } catch (e) {
      if (mine === turn.current) setError((e as Error).message);
    }
  }, [path]);
  useEffect(() => { setData(null); setError(""); void load(); return () => { turn.current++; }; }, [load]);
  const wait = typeof every === "number" ? every : data ? every(data) : 0;
  const due = error && !wait ? 5000 : wait;
  useEffect(() => {
    if (!due) return;
    const timer = setInterval(() => void load(), due);
    return () => clearInterval(timer);
  }, [due, load]);
  return { data, error, reload: load, setData };
}

/** Uma ação por vez, com o erro pronto para mostrar. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const run = async (work: () => Promise<unknown>) => {
    if (busy) return;
    setBusy(true);
    setError("");
    try { await work(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  return { busy, error, run };
}

export const moment = (value: string) =>
  new Date(value).toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" });

/** Dia sem hora: não pode mudar com o fuso. */
export const day = (value: string) => value.split("-").reverse().join("/");

export const weight = (bytes: number) => {
  const [value, unit] = bytes >= 1e9 ? [bytes / 1e9, "GB"] : [bytes / 1e6, "MB"];
  return `${value.toLocaleString("pt-BR", { maximumFractionDigits: 1 })} ${unit}`;
};

export const clock = (seconds: number) => {
  const s = Math.max(Math.floor(seconds), 0);
  const tail = `${String(Math.floor(s / 60) % 60).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  return s >= 3600 ? `${Math.floor(s / 3600)}:${tail}` : tail;
};
