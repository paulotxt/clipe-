import { join } from "node:path";
import { expect, test } from "@playwright/test";
import { folder } from "../playwright.config";

const shots = process.env.CLIPPER_SHOTS;

test("do vídeo longo ao arquivo final, sem terminal", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const shot = async (name: string) => {
    if (shots) await page.screenshot({ path: join(shots, `${name}.png`), fullPage: true });
  };
  const failures: string[] = [];
  page.on("response", (r) => { if (r.status() >= 500) failures.push(`${r.status()} ${r.url()}`); });
  page.on("pageerror", (e) => failures.push(e.message));
  page.on("console", (m) => { if (m.text().includes("Content Security Policy")) failures.push(m.text()); });
  await page.goto("/");
  await expect(page.getByText("Nenhum projeto ainda")).toBeVisible();
  await page.getByRole("link", { name: "Novo projeto" }).last().click();
  await page.getByLabel("Arquivo ou link do vídeo").fill(join(folder, "entrevista.mp4"));
  await page.getByRole("button", { name: "Encontrar cortes" }).click();
  await expect(page).toHaveURL(/novo/); // Sem a declaração de direitos, não sai do lugar.
  await page.getByLabel(/tenho autorização/).check();
  await page.getByLabel("Quem autorizou").fill("Teste automatizado");
  await page.getByRole("radio", { name: /^Limpo/ }).check();
  await expect(page.getByRole("checkbox", { name: /jogadas sem fala/ })).not.toBeChecked(); // Imagem só sai se pedir.
  await expect(page.locator('input[name="style"]')).toHaveCount(4);
  await page.getByRole("button", { name: "Ver todos" }).click();
  await expect.poll(() => page.locator("fieldset img").evaluateAll((all) =>
    all.map((img) => { (img as HTMLImageElement).loading = "eager"; return (img as HTMLImageElement).naturalWidth; }))).toEqual(Array(13).fill(400));
  await expect(page.getByText("Conectado, plano Max.")).toBeVisible();
  await expect(page.getByLabel("Teto de uso")).toHaveValue("2,50");
  await page.getByLabel("Teto de uso").fill("1,75");
  await page.getByLabel("Idioma da fala").selectOption("pt");
  await page.getByRole("radio", { name: /^Neon/ }).check();
  await page.getByRole("radio", { name: /^Imagem inteira/ }).check();
  await shot("novo");
  await page.getByRole("button", { name: "Encontrar cortes" }).click();
  await expect(page.getByRole("progressbar")).toBeVisible();
  await shot("processando");
  await expect(page.getByText("Para revisar")).toHaveCount(2);
  // O próximo projeto já vem com as escolhas deste, menos a declaração de direitos e as jogadas.
  await page.getByRole("link", { name: "Novo projeto" }).click();
  await expect(page.getByLabel("Teto de uso")).toHaveValue("1,75");
  await expect(page.getByLabel("Idioma da fala")).toHaveValue("pt");
  await expect(page.getByRole("radio", { name: /^Neon/ })).toBeChecked(); // Fora dos 4, mas é o escolhido.
  await expect(page.locator('input[name="style"]')).toHaveCount(5);
  await expect(page.getByRole("radio", { name: /^Imagem inteira/ })).toBeChecked();
  for (const box of await page.locator('input[name="rights"]').all()) await expect(box).not.toBeChecked();
  await expect(page.getByRole("checkbox", { name: /jogadas sem fala/ })).not.toBeChecked();
  await shot("novo-lembrado");
  await page.goBack();
  await expect(page.getByText("Para revisar")).toHaveCount(2);
  await shot("cortes");

  await page.getByRole("link", { name: "Revisar corte 1" }).click();
  const line = page.getByLabel(/Texto da linha/).nth(2);
  await expect(line).toBeVisible();
  // Legenda e textos abertos; o resto recolhido, com o valor no título.
  await expect(page.getByLabel("Título")).toBeVisible();
  await expect(page.getByLabel("Frase na tela", { exact: true })).toBeHidden();
  await expect(page.locator("summary", { hasText: "Visual" })).toContainText("Neon, Imagem inteira");
  await expect(page.locator("summary", { hasText: "Frase na tela" })).toContainText("Nenhuma");
  await expect(page.getByText("A IA pediu para conferir")).toBeVisible();
  await page.locator("summary", { hasText: "Início e fim" }).click();
  await expect(page.locator("[data-inside]").first()).toBeInViewport(); // A conversa abre no trecho.
  await page.locator("summary", { hasText: "Início e fim" }).click();
  // Com a página rolada, o vídeo, o aviso e o botão de aprovar continuam juntos à vista.
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.getByLabel(/Texto da linha/).nth(30).scrollIntoViewIfNeeded();
  for (const seen of [page.locator("video"), page.getByText("A IA pediu para conferir"), page.getByRole("button", { name: "Rejeitar" })])
    await expect(seen).toBeInViewport({ ratio: 1 });
  if (shots) await page.screenshot({ path: join(shots, "revisao-rolada.png") });
  await page.setViewportSize({ width: 1280, height: 720 });
  // Shift e a roda do mouse mudam o zoom, sem tirar da tela a linha que estava em cima.
  const zoom = () => page.evaluate(() => Number(getComputedStyle(document.documentElement).zoom));
  const topLine = () => page.evaluate(() => [...document.querySelectorAll("ol > li")].findIndex((li) => li.getBoundingClientRect().bottom > 0));
  const topBefore = await topLine();
  await page.mouse.move(800, 400);
  await page.keyboard.down("Shift");
  for (let i = 0; i < 3; i++) await page.mouse.wheel(0, -100);
  await expect.poll(zoom).toBeCloseTo(1.3);
  await expect(page.getByText("Zoom 130%")).toBeVisible();
  expect(Math.abs(await topLine() - topBefore)).toBeLessThanOrEqual(1);
  await expect(page.locator("video")).toBeInViewport({ ratio: 1 });
  if (shots) await page.screenshot({ path: join(shots, "zoom-130.png") });
  for (let i = 0; i < 4; i++) await page.mouse.wheel(0, 100);
  await page.evaluate(() => dispatchEvent(new WheelEvent("wheel", { deltaX: 100, shiftKey: true, cancelable: true }))); // O jeito do Windows.
  await expect.poll(zoom).toBeCloseTo(0.8);
  await page.keyboard.up("Shift");
  await page.mouse.wheel(0, 100); // Sem a tecla, a roda só rola.
  await page.reload(); // O zoom é lembrado.
  await expect.poll(zoom).toBeCloseTo(0.8);
  await page.keyboard.press("Control+0");
  await expect.poll(zoom).toBe(1);
  const old = await page.locator("video").getAttribute("src");
  await line.fill("Mudança!");
  await page.getByLabel("Palavra em destaque").nth(2).selectOption("Mudança!");
  await expect(page.getByRole("button", { name: "Aprovar este corte" })).toBeDisabled();
  page.once("dialog", (dialog) => dialog.dismiss());
  await page.getByRole("link", { name: "Voltar aos cortes" }).click();
  await expect(line).toHaveValue("Mudança!"); // Cancelar a saída mantém a edição.
  await page.getByRole("button", { name: "Salvar" }).click();
  await expect(page.getByText("Mudanças não salvas")).toHaveCount(0);
  await expect(page.locator("video")).not.toHaveAttribute("src", old!);
  await expect(line).toHaveValue("Mudança!");
  await page.getByRole("button", { name: /Ouvir a linha/ }).nth(8).click();
  await expect.poll(() => page.locator("video").evaluate((v: HTMLVideoElement) => v.currentTime)).toBeGreaterThan(1.5);
  await shot("revisao");
  const before = await page.locator("video").getAttribute("src");
  await page.getByText("Tirar fala", { exact: true }).nth(5).click();
  await page.getByRole("button", { name: "Tirar a linha toda" }).nth(0).click();
  await expect(page.getByText("Tirar fala (linha toda)")).toBeVisible();
  await shot("tirar-fala");
  await page.getByRole("button", { name: "Salvar" }).click();
  await expect(page.locator("video")).not.toHaveAttribute("src", before!);
  await expect(page.getByText("Tirar fala (linha toda)")).toBeVisible();

  await page.getByRole("button", { name: "Aprovar este corte" }).click();
  await page.getByRole("button", { name: "Gerar vídeo final" }).click();
  const download = page.getByRole("link", { name: "Baixar vídeo final" });
  await expect(download).toBeVisible();
  const [file] = await Promise.all([page.waitForEvent("download"), download.click()]);
  expect(file.suggestedFilename()).toMatch(/final.*\.mp4$/);

  await expect(page.getByRole("link", { name: "Postar no TikTok" })).toBeVisible();
  await shot("pronto");
  await page.getByRole("link", { name: "Postar no YouTube" }).click(); // Sem conexão: à mão.
  await page.getByRole("button", { name: "Copiar título" }).click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBeTruthy();
  await expect(page.getByRole("button", { name: "Copiar descrição" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Abrir o envio do YouTube" })).toHaveAttribute("href", "https://www.youtube.com/upload");
  await shot("youtube-a-mao");
  await page.getByRole("link", { name: "Cronograma" }).click();
  await expect(page.getByText(/^1 corte, em/)).toBeVisible();
  await page.getByRole("button", { name: "Montar cronograma" }).click();
  await expect(page.getByText("Planejado", { exact: true })).toHaveCount(2);
  await shot("cronograma");

  await page.getByRole("link", { name: "Publicações" }).click();
  await page.getByRole("button", { name: "Copiar texto do TikTok" }).click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toContain("Olha isso");
  await shot("publicacoes");
  await page.getByRole("link", { name: /Postar no TikTok/ }).click();
  await page.getByRole("button", { name: "Copiar texto" }).click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toContain("Olha isso");
  await expect(page.getByRole("link", { name: "Abrir o envio do TikTok" })).toHaveAttribute("href", /^https:\/\/www\.tiktok\.com\//);
  await expect(page.getByRole("link", { name: "Baixar vídeo final" })).toBeVisible();
  await page.getByRole("button", { name: "Já postei" }).click();
  await expect(page.getByText("Você marcou como postado")).toBeVisible();
  await shot("tiktok");
  await page.getByRole("link", { name: "Voltar às publicações" }).click();
  await expect(page.getByText("TikTok: você marcou como postado")).toBeVisible();
  await page.getByRole("link", { name: "Desempenho" }).click();
  await expect(page.getByText("Poucos dados: 0 de 8")).toHaveCount(2);
  await expect(page.getByText("Desatualizada")).toHaveCount(1);
  await expect(page.getByLabel("TikTok, postado em")).not.toHaveValue(""); // Vem do “Já postei”.
  await page.getByLabel("Visualizações").nth(1).fill("12.345");
  await page.getByRole("button", { name: /Salvar TikTok/ }).click();
  await expect(page.getByText("Anotado em")).toBeVisible();
  await expect(page.getByLabel("Visualizações").nth(1)).toHaveValue("12345");
  await shot("desempenho");
  await page.getByRole("link", { name: "Publicações" }).click();
  await page.getByRole("link", { name: /Postar no YouTube/ }).click();
  await page.getByRole("link", { name: "conecte o YouTube em Contas" }).click();
  await expect(page.getByText("Não configurado")).toHaveCount(1);
  await expect(page.getByText("Envio automático indisponível")).toBeVisible();
  await shot("contas");
  await page.getByRole("button", { name: "Escolher arquivo do Google" }).click();
  await page.getByRole("button", { name: "Conectar" }).click(); // Google de mentira: volta sozinho.
  await expect(page.getByText("Canal de teste")).toBeVisible();
  expect(page.url()).not.toContain("code=");
  await shot("conectado");
  await page.getByRole("link", { name: "Publicações" }).click();
  await page.getByRole("link", { name: /Postar no YouTube/ }).click();
  await expect(page.getByLabel("Agendar para ficar público sozinho")).toBeChecked(); // Veio do cronograma.
  await page.getByLabel("Agendar para ficar público sozinho").uncheck();
  const publish = page.getByRole("button", { name: "Enviar como privado" });
  await expect(publish).toBeDisabled(); // Falta responder às declarações.
  for (const answer of await page.getByRole("radio", { name: "Não", exact: true }).all()) await answer.check();
  await shot("publicar");
  await publish.dblclick();
  await expect(page.getByText("No YouTube, privado")).toHaveCount(1);
  await expect(page.getByRole("link", { name: "Abrir no YouTube" })).toHaveAttribute("href", "https://youtu.be/video-1");
  await shot("enviado");
  await page.getByRole("link", { name: "Abrir a revisão" }).click();
  await page.getByLabel("Título").fill("Título novo");
  await expect(page.getByText("Salvar derruba a aprovação")).toBeVisible();
  await page.getByRole("button", { name: "Salvar" }).click();
  await expect(page.getByText("A aprovação caiu")).toBeVisible();
  await page.getByRole("link", { name: "Publicações" }).click();
  await expect(page.getByText("Nada pronto ainda")).toBeVisible();
  await page.getByRole("link", { name: "Contas" }).click();
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Desconectar" }).click();
  await expect(page.getByText("o acesso foi cancelado no Google")).toBeVisible();
  await page.getByRole("link", { name: "Configurações" }).click();
  await expect(page.getByText("Ligado")).toBeVisible();
  await expect(page.getByText("Vídeos de versões substituídas: 2 itens")).toBeVisible();
  await expect(page.getByText("Vídeos de avaliação; o Clipper nunca apaga")).toBeVisible();
  await page.getByRole("button", { name: "Escolher segunda pasta" }).click();
  await expect(page.getByText(/Pasta: .*Copias do Clipper/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Trocar pasta" })).toBeVisible();
  await expect(page.getByText("Claude Code 9.9.9")).toBeVisible();
  await shot("configuracoes");
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Limpar" }).click();
  await expect(page.getByText("Nada sobrando para limpar agora")).toBeVisible();
  await expect(page.getByText(/liberados/)).toBeVisible();
  await page.getByRole("link", { name: "entrevista" }).click();
  page.once("dialog", (dialog) => dialog.dismiss());
  await page.getByRole("button", { name: "Apagar projeto" }).click();
  await expect(page.getByRole("heading", { name: "entrevista" })).toBeVisible();
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Apagar projeto" }).click();
  await expect(page.getByText("Nenhum projeto ainda")).toBeVisible();
  await page.getByRole("link", { name: "Publicações" }).click();
  await expect(page.getByText("No YouTube, privado")).toBeVisible(); // O histórico fica.
  await page.route("**/api/health", (route) => route.abort());
  await expect(page.getByText("ícone do Clipper na Área de Trabalho")).toBeVisible();
  expect(failures).toEqual([]);
});
