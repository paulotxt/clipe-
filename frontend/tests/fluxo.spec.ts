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
  await expect.poll(() => page.locator("fieldset img").evaluateAll((all) =>
    all.map((img) => { (img as HTMLImageElement).loading = "eager"; return (img as HTMLImageElement).naturalWidth; }))).toEqual(Array(13).fill(400));
  await shot("novo");
  await page.getByRole("button", { name: "Encontrar cortes" }).click();
  await expect(page.getByRole("progressbar")).toBeVisible();
  await shot("processando");
  await expect(page.getByText("Para revisar")).toHaveCount(2);
  await shot("cortes");

  await page.getByRole("link", { name: "Revisar corte 1" }).click();
  const line = page.getByLabel(/Texto da linha/).nth(2);
  await expect(line).toBeVisible();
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
  await page.getByRole("link", { name: /Publicar no YouTube/ }).click();
  await expect(page.getByRole("alert")).toContainText("Conecte o YouTube");
  await page.getByRole("link", { name: "Abrir Contas" }).click();
  await expect(page.getByText("Não configurado")).toHaveCount(1);
  await expect(page.getByText("Envio automático indisponível")).toBeVisible();
  await shot("contas");
  await page.getByRole("button", { name: "Escolher arquivo do Google" }).click();
  await page.getByRole("button", { name: "Conectar" }).click(); // Google de mentira: volta sozinho.
  await expect(page.getByText("Canal de teste")).toBeVisible();
  expect(page.url()).not.toContain("code=");
  await shot("conectado");
  await page.getByRole("link", { name: "Publicações" }).click();
  await page.getByRole("link", { name: /Publicar no YouTube/ }).click();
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
  expect(failures).toEqual([]);
});
