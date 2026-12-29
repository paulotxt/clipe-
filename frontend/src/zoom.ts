import { useEffect, useState } from "react";

const MEMORY = "zoom", LEAST = 0.5, MOST = 2;
const clamp = (value: number) => Math.min(Math.max(value, LEAST), MOST);

function apply(value: number) {
  const root = document.documentElement, top = scrollY, before = root.currentCSSZoom ?? 1;
  root.style.zoom = String(value);
  root.style.setProperty("--zoom", String(value)); // Para as alturas medidas pela janela.
  scrollTo(scrollX, top * value / before);
  try { localStorage.setItem(MEMORY, String(value)); } catch { /* Sem espaço: só não lembra. */ }
}

/** Shift e a roda do mouse mudam o tamanho da tela. Com Ctrl, quem faz isso é o próprio Edge.
 *  Devolve o zoom a mostrar, ou nulo quando nada mudou há pouco. */
export function useZoom() {
  const [shown, setShown] = useState<number | null>(null);
  useEffect(() => {
    let exact = clamp(Number(localStorage.getItem(MEMORY)) || 1), timer = 0;
    const change = (value: number) => {
      exact = clamp(value);
      const round = Math.round(exact * 100) / 100;
      apply(round);
      setShown(round);
      clearTimeout(timer);
      timer = window.setTimeout(() => setShown(null), 1500);
    };
    if (exact !== 1) apply(exact);
    const wheel = (event: WheelEvent) => {
      if (!event.shiftKey || event.ctrlKey) return;
      event.preventDefault();
      // Com Shift, o Windows entrega a roda como rolagem para o lado.
      change(exact - (event.deltaY || event.deltaX) / 1000);
    };
    // Ctrl+0 é a tecla do Edge para voltar a 100%: vale para os dois.
    const key = (event: KeyboardEvent) => {
      if (event.ctrlKey && (event.code === "Digit0" || event.code === "Numpad0")) change(1);
    };
    addEventListener("wheel", wheel, { passive: false });
    addEventListener("keydown", key);
    return () => { clearTimeout(timer); removeEventListener("wheel", wheel); removeEventListener("keydown", key); };
  }, []);
  return shown;
}
