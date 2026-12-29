"""Uso pelo terminal: `clipper cortes <vídeo>`, `clipper transcrever <vídeo>` e `clipper servir`."""

import argparse
import json
import logging
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app import sources, window
from app.core.config import HOST, SCREENS, Settings, load_settings
from app.core.errors import ClipperError
from app.core.files import atomic_path, read_json
from app.db import backup, jobs, projects, selections, versions
from app.db.database import connect, migrate
from app.editing import captions

LAYOUTS = {"auto": "auto", "centro": "center", "desfocado": "blur", "camera": "camera"}


def _amount(text: str) -> float:
    return float(text.replace(",", "."))


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser(prog="clipper")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("abrir", help="liga o Clipper e abre a tela no navegador")
    commands.add_parser(
        "janela", help="abre em janela própria; fechada, termina os cortes e desliga"
    )
    commands.add_parser("atalho", help="cria o ícone do Clipper na Área de Trabalho")
    commands.add_parser("servir", help="liga a tela, a API e o worker, sem abrir o navegador")
    transcribe = commands.add_parser("transcrever", help="só transcreve um vídeo")
    select = commands.add_parser("cortes", help="transcreve e escolhe os melhores trechos")
    for command in (transcribe, select):
        command.add_argument("video", help="caminho do arquivo ou link direto")
        rights = command.add_mutually_exclusive_group()
        rights.add_argument("--meu", action="store_true", help="declaro que o vídeo é meu")
        rights.add_argument("--autorizado", metavar="QUEM", help="tenho autorização; diga de quem")
        command.add_argument("--idioma", help="pt, en... Sem isto, detecta sozinho")
    select.add_argument("--modelo", choices=selections.MODELS, help="padrão: opus")
    select.add_argument("--teto", type=_amount, metavar="US$", help="padrão: 2,50 por análise")
    select.add_argument(
        "--jogadas",
        action="store_true",
        help="procura também jogadas sem fala; envia imagens do vídeo à IA",
    )
    select.add_argument("--so-lista", action="store_true", help="não gera os vídeos")
    export = commands.add_parser("exportar", help="gera de novo os vídeos de um projeto")
    export.add_argument("projeto", help="código do projeto, mostrado no fim de `cortes`")
    export.add_argument("--corte", type=int, metavar="N", help="só o corte de número N")
    for command in (select, export):
        command.add_argument("--final", action="store_true", help="qualidade final, em 1080x1920")
        command.add_argument(
            "--enquadramento", choices=LAYOUTS, help="auto, centro, desfocado ou camera"
        )
        command.add_argument(
            "--estilo",
            choices=captions.NAMES,
            help=f"visual da legenda; padrão em vídeo novo: {captions.DEFAULT}",
        )
    restore = commands.add_parser("restaurar", help="troca o banco por uma cópia de segurança")
    restore.add_argument("copia", type=Path, help="arquivo clipper-....db")
    args = parser.parse_args()
    try:
        settings = load_settings()
        if args.command == "atalho":
            print(f"Atalho criado: {window.create_shortcut()}")
            return 0
        if args.command == "restaurar":  # Antes de abrir o banco atual: ele pode estar ruim.
            return _restore(settings, args.copia)
        if args.command in ("servir", "abrir", "janela"):
            _backup(settings)
        migrate(settings.db_path)
        if args.command == "servir":
            return _serve(settings)
        if args.command == "abrir":
            return _open(settings)
        if args.command == "janela":
            return _open(settings, own_window=True)
        if args.command == "exportar":
            return _export(settings, args.projeto, args, args.corte)
        return _process(settings, args)
    except ClipperError as exc:
        print(f"\n{exc.message}", file=sys.stderr)
        return 1
    except sqlite3.DatabaseError as exc:
        if isinstance(exc, sqlite3.OperationalError | sqlite3.IntegrityError):
            raise
        print("\nO banco do Clipper está com defeito. Veja em docs/SETUP.md, na parte "
              '"Cópia de segurança", como voltar a uma cópia.', file=sys.stderr)  # fmt: skip
        return 1


def _backup(settings: Settings) -> None:
    for copy in (backup.automatic, backup.automatic_second):
        try:
            copy(settings)
        except (
            ClipperError,
            OSError,
        ) as exc:  # Sem cópia ainda dá para trabalhar, mas o usuário precisa saber.
            why = "Não consegui conferir as cópias."
            if isinstance(exc, ClipperError):
                why = exc.message
            print(f"Atenção: {why}", file=sys.stderr)


def _restore(settings: Settings, file: Path) -> int:
    if _running(f"http://{HOST}:{settings.port}"):
        raise ClipperError("in_use", "Feche o Clipper antes de restaurar uma cópia.")
    print(f"Tudo o que mudou depois da cópia sai da tela: {file}")
    print("Os cortes voltam sem aprovação, e envios feitos depois dela não aparecem no histórico.")
    if input("Digite RESTAURAR para continuar: ").strip() != "RESTAURAR":
        print("Nada mudou.")
        return 1
    aside, transcripts, failed = backup.restore(settings, file)
    print("Cópia restaurada. Antes de enviar de novo um vídeo, confira no YouTube e no TikTok.")
    if transcripts:
        print(f"Transcrições que faltavam e voltaram: {transcripts}.")
    if failed:
        print(f"Transcrições que não consegui gravar: {failed}. Veja o espaço no disco e restaure "
              "a mesma cópia de novo.")  # fmt: skip
    if aside:
        print(f"O banco anterior ficou guardado em: {aside}")
    return 0


def _start_worker(*extra: str) -> "subprocess.Popen[bytes]":
    # Se já houver um worker ligado, este sai sozinho e o outro atende a fila.
    # Grupo próprio: Ctrl+C chega só aqui, e o cancelamento passa pela fila.
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
    # A entrada fica aberta enquanto este programa viver: se ele for encerrado, o worker percebe.
    return subprocess.Popen(
        [sys.executable, "-m", "app.worker", "--with-parent", *extra],
        creationflags=flags,
        stdin=subprocess.PIPE,
    )


def _serve(settings: Settings, until: Callable[[], None] | None = None) -> int:
    """`until`: espera o que desliga o Clipper. Sem isto, só Ctrl+C ou fechar o terminal."""
    import uvicorn

    from app.api.main import create_app

    worker = _start_worker()
    try:
        print(f"Clipper ligado em http://{HOST}:{settings.port} (Ctrl+C para desligar)")
        server = uvicorn.Server(
            uvicorn.Config(
                create_app(settings),
                host=HOST,
                port=settings.port,
                log_level="warning",
                # Um vídeo que a janela fechada deixou pela metade seguraria o Clipper ligado.
                timeout_graceful_shutdown=5,
            )  # fmt: skip
        )
        if until:

            def stop() -> None:
                try:
                    until()
                finally:
                    server.should_exit = True

            threading.Thread(target=stop, daemon=True).start()
        server.run()
    finally:
        worker.terminate()
        worker.wait()
    return 0


def _running(url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/api/health", timeout=2) as answer:  # noqa: S310
            return "worker_on" in json.loads(answer.read())
    except (OSError, ValueError):
        return False


def _busy(settings: Settings) -> bool:
    """Corte ou envio pela metade. Sem o worker ninguém os terminaria: então não conta."""
    with connect(settings.db_path) as db:
        return bool(
            db.execute(
                """SELECT EXISTS (SELECT 1 FROM worker_status WHERE seen_at > ?) AND (
                       EXISTS (SELECT 1 FROM jobs WHERE status IN ('queued', 'running'))
                       OR EXISTS (SELECT 1 FROM publications
                                  WHERE status IN ('pending', 'sending')))""",
                (time.time() - 60,),
            ).fetchone()[0]
        )


def _open(settings: Settings, own_window: bool = False) -> int:
    url = f"http://{HOST}:{settings.port}"
    profile = settings.data_dir / "janela"
    if own_window:
        window.edge()  # Sem o Edge, avisa antes de ligar o resto.
    if not SCREENS.is_dir():
        raise ClipperError("no_screens", "A tela ainda não foi montada. Veja docs/SETUP.md.")
    if _running(url):  # Já estava ligado em outra janela.
        window.show(url, profile) if own_window else webbrowser.open(url)
        return 0
    with socket.socket() as probe:
        if probe.connect_ex((HOST, settings.port)) == 0:
            raise ClipperError(
                "port_busy",
                f"Outro programa usa a porta {settings.port}. Feche-o ou mude CLIPPER_PORT.",
            )

    def ready() -> bool:
        for _ in range(60):
            if _running(url):
                return True
            time.sleep(0.5)
        return False

    def window_life() -> None:
        window.clear_cache(profile)
        if ready():
            window.show(url, profile)
            window.wait_close(profile)
            quiet = 0  # Três vezes seguidas: dá tempo de uma janela reaberta aparecer.
            while quiet < 3:
                quiet = 0 if window.is_open(profile) or _busy(settings) else quiet + 1
                time.sleep(1)

    def show() -> None:
        if ready():
            webbrowser.open(url)

    if own_window:
        return _serve(settings, window_life)
    threading.Thread(target=show, daemon=True).start()
    print("Deixe esta janela aberta enquanto usa o Clipper. Fechar a janela desliga tudo.")
    return _serve(settings)


def _ask_rights() -> tuple[str, str]:
    print("Antes de começar, sobre os direitos deste vídeo:")
    print(f"  1. {projects.RIGHTS_TEXT['own']}\n  2. {projects.RIGHTS_TEXT['authorized']}")
    choice = input("Digite 1 ou 2 (qualquer outra tecla cancela): ").strip()
    if choice == "1":
        return "own", ""
    if choice == "2":
        return "authorized", input("Quem autorizou e onde está o registro? ")
    raise ClipperError("rights_required", "Sem a declaração de direitos, nada foi processado.")


def _process(settings: Settings, args: argparse.Namespace) -> int:
    selecting = args.command == "cortes"
    wanted = selections.order(settings, args.modelo, args.teto, args.jogadas) if selecting else None
    adapter, ref = sources.resolve(settings, args.video)
    if args.meu:
        basis, note = "own", ""
    elif args.autorizado is not None:
        basis, note = "authorized", args.autorizado
    else:
        basis, note = _ask_rights()
    new = projects.NewProject(
        adapter.display_name(ref), adapter.kind, ref, basis, note, args.idioma
    )
    with connect(settings.db_path) as db:
        project_id, job_id = projects.create(db, new, wanted)
    status, message = _follow(settings, job_id, _start_worker("--until-idle"))
    print(f"\n{message}")
    if status != "done":
        return 1
    if selecting:
        target = settings.project_dir(project_id) / "cortes.txt"
        with connect(settings.db_path) as db:
            data = selections.latest(db, project_id)
        _write_clips(data, target)
        print(f"Lista dos cortes: {target}")
        if args.so_lista or not data["clips"]:
            return 0
        return _export(settings, project_id, args)
    target = settings.project_dir(project_id) / "transcript" / "transcricao.txt"
    _write_text(settings.project_dir(project_id) / "transcript" / "transcript.json", target)
    print(f"Arquivo para ler: {target}")
    return 0


def _export(
    settings: Settings, project_id: str, args: argparse.Namespace, position: int | None = None
) -> int:
    layout = LAYOUTS[args.enquadramento] if args.enquadramento else None
    order = jobs.RenderOrder("final" if args.final else "preview", layout, position, args.estilo)
    with connect(settings.db_path) as db:
        projects.get(db, project_id)
        pending = jobs.active(db, project_id)
    if pending:  # Ficou pela metade, por exemplo porque o computador desligou.
        print("Terminando antes a tarefa que já estava em andamento.")
        _follow(settings, pending, _start_worker("--until-idle"))
        print()
    with connect(settings.db_path) as db:
        versions.clips_to_render(db, project_id, position)
        job_id = jobs.create(db, project_id, order)
    status, message = _follow(settings, job_id, _start_worker("--until-idle"))
    print(f"\n{message}")
    if status != "done":
        return 1
    print(f"Pasta dos vídeos: {settings.project_dir(project_id) / 'cortes'}")
    print(f"Código do projeto: {project_id}")
    return 0


def _follow(settings: Settings, job_id: str, worker: "subprocess.Popen[bytes]") -> tuple[str, str]:
    while True:
        try:
            with connect(settings.db_path) as db:
                job = jobs.get(db, job_id)
            print(f"\r{job['progress']:4.0%}  {job['message'] or '':<60}", end="", flush=True)
            if job["status"] not in ("queued", "running"):
                return job["status"], job["message"]
            code = worker.poll()
            if code == 0:
                # Outro worker cuidava da fila e pode ter parado. Se ainda vive, este sai sozinho.
                time.sleep(5)
                worker = _start_worker("--until-idle")
            elif code:
                raise ClipperError(
                    "worker_stopped",
                    "O processamento parou de repente. Rode o comando de novo para continuar.",
                )
            time.sleep(0.5)
        except KeyboardInterrupt:
            with connect(settings.db_path) as db:
                jobs.request_cancel(db, job_id)
            print("\nCancelando...")


def _clock(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 3600}:{whole // 60 % 60:02d}:{whole % 60:02d}"


def _write_clips(data: dict[str, Any], target: Path) -> None:
    out = [data["note"], "As notas são estimativas da IA, não previsão de resultado.", ""]
    for clip in data["clips"]:
        scores = ", ".join(f"{name} {value}" for name, value in clip["scores"].items())
        out += [
            f"=== {clip['position']}. {clip['title']}",
            f"Tempo: {_clock(clip['start'])} a {_clock(clip['end'])} "
            f"({clip['end'] - clip['start']:.0f} s), {clip['kind']}",
            f"Por quê: {clip['reason']}",
            f"Conferir: {clip['risks'] or 'nada apontado'}",
            f"Notas estimadas: {scores}",
            f"Fala: {clip['text']}",
            "",
        ]
    if data["rejected"]:
        out.append("=== Deixados de fora")
        out += [f"{_clock(x['start'])} a {_clock(x['end'])} | {x['title']} | {x['reason']}"
                for x in data["rejected"]]  # fmt: skip
    with atomic_path(target) as tmp:
        tmp.write_text("\n".join(out) + "\n", encoding="utf-8")


def _write_text(source: Path, target: Path) -> None:
    data = read_json(source)
    lines = [f"[{int(s['start'] // 60):02d}:{s['start'] % 60:04.1f}] {s['text']}"
             for s in data["segments"]]  # fmt: skip
    with atomic_path(target) as tmp:
        tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    raise SystemExit(main())
