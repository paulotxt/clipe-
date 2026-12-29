# Clipper

Transforma um vídeo longo em cortes verticais com legenda animada, prontos para YouTube Shorts e TikTok. Roda no seu computador, com tela própria, e **nada é publicado sem a sua aprovação**.

![Legenda Pulo](frontend/public/estilos/pulo.webp) ![Legenda Cascata](frontend/public/estilos/cascata.webp)

## O que ele faz

1. **Recebe o vídeo:** um arquivo do computador, um link direto ou um link de compartilhar do Google Drive ou do Dropbox.
2. **Transcreve** a fala no próprio computador, palavra por palavra.
3. **Escolhe os melhores trechos** com o Claude, usando o seu Claude Code. As notas são estimativas, não promessa de resultado.
4. **Enquadra na vertical:**
   - live ou jogo com câmera: quem joga em cima, o jogo embaixo;
   - podcast e entrevista: segue o rosto de quem aparece;
   - sem câmera nem rosto claro: imagem inteira com fundo desfocado.
5. **Põe legenda animada** em português, mesmo quando o vídeo é em outro idioma. O áudio não muda.
6. **Escreve** título, descrição e hashtags.
7. **Mostra tudo para você revisar:** corrigir a legenda, ajustar o início e o fim, tirar uma fala, trocar o estilo.
8. **Gera o vídeo final** em 1080×1920, só depois de aprovado.
9. **Ajuda a postar:** botões que abrem o YouTube e o TikTok, textos prontos para copiar e um cronograma com os dias de cada postagem.

## Estilos de legenda

| Pulo (padrão) | Impacto | Pílula |
|---|---|---|
| ![Pulo](frontend/public/estilos/pulo.webp) | ![Impacto](frontend/public/estilos/impacto.webp) | ![Pílula](frontend/public/estilos/pilula.webp) |
| **Marca-texto** | **Editorial** | **Neon** |
| ![Marca-texto](frontend/public/estilos/marcador.webp) | ![Editorial](frontend/public/estilos/editorial.webp) | ![Neon](frontend/public/estilos/neon.webp) |

São 13 ao todo. Os outros: Cascata, Limpo, Destaque, Caixa, Karaokê, Palavra e Etiqueta.

## Baixar e rodar

Feito para **Windows 10 ou 11, 64 bits**. Não precisa de placa de vídeo dedicada.

### 1. Programas necessários

Rode no PowerShell o que ainda não tiver:

```powershell
winget install --id astral-sh.uv -e
```

```powershell
winget install --id OpenJS.NodeJS.LTS -e
```

```powershell
winget install --id Gyan.FFmpeg -e
```

```powershell
winget install --id Anthropic.ClaudeCode -e
```

Depois feche o PowerShell, abra de novo, rode `claude` uma vez e faça o login. É preciso ter uma conta que dê acesso ao Claude Code; a escolha dos cortes usa o limite ou os créditos dela.

### 2. Baixar o Clipper

Nesta página, clique em **Code**, **Download ZIP** e extraia em uma pasta definitiva, como `Documentos\clipper`. O ícone aponta para essa pasta, então não a mude de lugar depois.

### 3. Instalar

Dê dois cliques em **`Instalar.cmd`**. Ele baixa as bibliotecas para dentro da pasta, monta a tela e cria o ícone na Área de Trabalho. O Windows pode avisar que o arquivo veio da internet.

### 4. Usar

Abra o **Clipper** pelo ícone, clique em **Novo projeto**, escolha o vídeo, declare que tem direito de usá-lo e clique em **Encontrar cortes**.

Na primeira vez, ele baixa o modelo de transcrição, de cerca de 0,5 GB. Vídeos longos demoram: o computador precisa ficar ligado e sem dormir.

O passo a passo completo, o uso pelo terminal e a cópia de segurança estão em [docs/SETUP.md](docs/SETUP.md).

## Privacidade

- O vídeo, a transcrição e os projetos ficam na pasta `data`, no seu computador. Ela não vai para o GitHub.
- Para escolher os cortes, o **texto** da transcrição vai para a sua conta do Claude. Imagens do vídeo só vão se você ligar "Procurar também jogadas sem fala".
- O servidor só atende o próprio computador (`127.0.0.1`).
- A chave do YouTube, se você conectar, fica no arquivo `.env`, que também não vai para o GitHub.

## Limites

- **Não baixa vídeos do YouTube.** Use o arquivo original.
- **YouTube:** sem conectar a conta, a postagem é manual. O envio automático está pronto e testado com simulação; o primeiro envio real ainda não foi feito.
- **Cronograma:** é um lembrete. Só sai sozinho o que foi agendado no próprio YouTube.
- **TikTok:** a postagem é manual. O Clipper entrega o vídeo e os textos.
- **Câmera de quem joga:** precisa ter moldura e ficar no mesmo lugar durante o corte.
- Use só conteúdo seu ou autorizado.

## Por dentro

| Parte | Feita com |
|---|---|
| Tela | React, TypeScript, Vite, Tailwind |
| Servidor e fila | Python 3.12, FastAPI, SQLite |
| Transcrição | faster-whisper |
| Escolha dos cortes e textos | Claude, pelo Claude Code |
| Rosto e câmera | OpenCV com YuNet |
| Vídeo e legendas | FFmpeg e libass |

- [Arquitetura](docs/ARCHITECTURE.md)
- [Decisões do projeto](docs/DECISIONS.md)
- [Limites das APIs](docs/API-LIMITS.md)
- [Andamento e testes](docs/SPRINTS.md)
- [Projetos estudados](docs/PROJETOS_ESTUDADOS.md)

Testes do servidor:

```powershell
uv run --directory backend pytest
```

## Licenças

O código do Clipper usa a [licença MIT](LICENSE): pode usar, mudar e distribuir, mantendo o aviso. Ela não cobre os arquivos de terceiros: as fontes seguem a [OFL](backend/app/render/fonts/OFL.txt) e o detector de rosto, a [licença do YuNet](backend/app/render/models/LICENSE-yunet.txt).
