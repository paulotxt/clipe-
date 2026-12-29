import json
import re
import sys

import numpy as np
import pytest
from conftest import FakeEngine, write_wav
from fastapi.testclient import TestClient
from test_pipeline import NoCancel, add

from app.analysis import lines as phrases
from app.analysis import prompts, provider, selector, texts
from app.analysis.provider import AIError, Answer, ClaudeCode
from app.api.main import create_app
from app.core.config import load_settings
from app.core.errors import Cancelled, ClipperError
from app.db import jobs, projects, selections
from app.worker import main as worker


def words_for(seconds, every=10):
    """Uma palavra por segundo; ponto final a cada `every` palavras."""
    return [
        {"text": f"p{i}" + ("." if i % every == every - 1 else ""), "start": i, "end": i + 0.8}
        for i in range(seconds)
    ]


def clip(first, last, **kw):
    return {"primeira": first, "ultima": last, "tipo": "dica", "gancho": "g", "titulo": "t",
            "motivo": "m", "riscos": ""} | kw  # fmt: skip


def verdict(n, first, last, ok=True, note=7):
    return {"candidato": n, "aprovado": ok, "primeira": first, "ultima": last, "parecer": "p",
            **dict.fromkeys(prompts.SCORES, note)}  # fmt: skip


def written(prompt, change=lambda text: text, **fields):
    """Resposta válida para a etapa de textos, a partir do que foi enviado."""
    clips, lines = [], []
    for part in prompt.split("### Corte ")[1:]:
        n = int(part.split("\n")[0])
        clips.append({"corte": n, "gancho": "Por que isso importa?",
                      "youtube_titulo": re.search("Título: (.*)", part)[1],
                      "youtube_descricao": "Sobre isso.", "youtube_hashtags": "#um #dois três",
                      "tiktok_legenda": "Olha isso", "tiktok_hashtags": "#um"}
                     | fields)  # fmt: skip
        for number, text in re.findall(r"^\[(\d+)\] \([\d.]+ s\) (.*)$", part, re.M):
            lines.append({"corte": n, "linha": int(number), "texto": change(text), "destaque": ""})
    return {"cortes": clips, "legendas": lines}


class FakeAI:
    """Provedor simulado: devolve as respostas na ordem ou aprova tudo."""

    def __init__(self, *answers, cost=0.1):
        self.answers = list(answers)
        self.cost = cost
        self.prompts = []

    def ask(self, model, system, prompt, schema, budget_usd, check_cancel, images=()):
        self.prompts.append(prompt)
        if schema is texts.SCHEMA and not (self.answers and "legendas" in str(self.answers[0])):
            return Answer(written(prompt), 0)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return Answer(answer, self.cost)


class Ledger:
    def __init__(self, budget=5.0):
        self.budget = budget
        self.calls = []

    def left(self):
        return self.budget - sum(self.calls)

    def open(self, purpose, estimate):
        self.calls.append(estimate)
        return len(self.calls) - 1

    def close(self, call, cost, ok):
        self.calls[call] = cost


def select(ai, tmp_path, seconds=300, ledger=None):
    lines = phrases.build(words_for(seconds))
    chooser = selector.Selector(
        ai, "opus", tmp_path, ledger or Ledger(), NoCancel(), "Vídeo de teste"
    )
    return chooser.run(lines)


def test_frases_seguem_pontuacao_e_pausa():
    words = [
        {"text": "Olá", "start": 0, "end": 0.4}, {"text": "mundo.", "start": 0.4, "end": 1},
        {"text": "Sem", "start": 1, "end": 1.2}, {"text": "ponto", "start": 1.3, "end": 2},
        {"text": "depois", "start": 4, "end": 5},
    ]  # fmt: skip
    lines = phrases.build(words)
    assert [x.text for x in lines] == ["Olá mundo.", "Sem ponto", "depois"]
    assert [(x.first, x.last) for x in lines] == [(0, 1), (2, 3), (4, 4)]


def test_corte_cai_no_silencio_sem_pegar_palavra_vizinha(tmp_path):
    # O som de cada palavra começa 0,14 s depois do que a transcrição diz.
    audio = np.zeros(16000 * 10)
    for i in range(10):
        audio[int((i + 0.14) * 16000) : int((i + 0.94) * 16000)] = 0.5
    write_wav(tmp_path / "a.wav", audio)
    start, end = phrases.edges(tmp_path / "a.wav", words_for(10), 3, 6)
    assert 2.94 <= start <= 3.14 and 6.94 <= end <= 7.14
    start, end = phrases.edges(tmp_path / "a.wav", words_for(10), 0, 9)
    assert 0 <= start <= 0.14 and 9.94 <= end <= 10


def test_blocos_cobrem_tudo_com_sobreposicao():
    lines = phrases.build(words_for(3 * 3600))
    blocks = selector.split(lines)
    assert {x.id for b in blocks for x in b} == {x.id for x in lines}
    for a, b in zip(blocks, blocks[1:], strict=False):
        assert a[-1].end - b[0].start >= prompts.MAX_SECONDS
    assert len(selector.split(phrases.build(words_for(600)))) == 1


def test_escolhe_ordena_e_explica(tmp_path):
    ai = FakeAI(
        {"trechos": [clip(1, 3), clip(5, 8), clip(10, 14), clip(10, 29)]},
        {"candidatos": [verdict(3, 11, 14), verdict(1, 1, 3), verdict(2, 5, 8, ok=False)]},
    )
    result = select(ai, tmp_path)
    assert [(c.first, c.last) for c in result.clips] == [(11, 14), (1, 3)]
    assert len(result.rejected) == 2  # Um reprovado e um longo demais.
    assert "2 de 4" in result.note
    assert "### Candidato 1" in ai.prompts[1] and "\n[4]" not in ai.prompts[1]


def test_trecho_curto_cresce_ate_o_minimo_sem_atravessar_pausa(tmp_path):
    ai = FakeAI({"trechos": [clip(20, 20)]}, {"candidatos": [verdict(1, 20, 21)]})
    result = select(ai, tmp_path)
    assert [(c.first, c.last) for c in result.clips] == [(20, 21)]
    words = words_for(30)
    late = [{**w, "start": w["start"] + 10, "end": w["end"] + 10} for w in words[20:]]
    lines = {x.id: x for x in phrases.build(words[:20] + late)}
    short = selector.Candidate(2, 2, "dica", "g", "t", "m", "", {})
    grown = selector._grow(short, lines)
    assert (grown.first, grown.last) == (1, 2)  # Depois há uma pausa de 10 s: cresce para trás.


def test_leitura_final_pode_buscar_o_desfecho_logo_depois(tmp_path):
    ai = FakeAI({"trechos": [clip(1, 3)]}, {"candidatos": [verdict(1, 1, 4)]})
    result = select(ai, tmp_path)
    assert (result.clips[0].first, result.clips[0].last) == (1, 4)
    assert "Vem depois: [4]" in ai.prompts[1] and "[5]" not in ai.prompts[1]


def test_duplicados_saem_antes_e_depois(tmp_path):
    ai = FakeAI(
        {"trechos": [clip(1, 5), clip(1, 6), clip(5, 9), clip(5, 14)]},
        {"candidatos": [verdict(1, 1, 5), verdict(2, 5, 9), verdict(3, 5, 14)][:2]},
    )
    result = select(ai, tmp_path)
    assert [(c.first, c.last) for c in result.clips] == [(1, 5), (5, 9)]
    ai = FakeAI(
        {"trechos": [clip(1, 5), clip(4, 9)]},
        {"candidatos": [verdict(2, 4, 9), verdict(1, 1, 5)]},
    )
    result = select(ai, tmp_path / "b")
    assert [(c.first, c.last) for c in result.clips] == [(4, 9)]
    assert "Repete" in result.rejected[0]["reason"]


@pytest.mark.parametrize(
    "bad",
    [
        None,
        {"trechos": [clip(1, 999)]},
        {"trechos": [clip(5, 2)]},
        {"trechos": [clip(1, 3, tipo="viral")]},
        {"trechos": [clip(True, 3)]},
        {"trechos": [clip(1, 3) | {"inicio": 12.5}]},
        AIError("bad_format", "x", 0.1),
    ],
)
def test_resposta_ruim_e_refeita_com_o_motivo(tmp_path, bad):
    ai = FakeAI(bad, {"trechos": [clip(1, 3)]}, {"candidatos": [verdict(1, 1, 3)]})
    assert len(select(ai, tmp_path).clips) == 1
    assert "recusada" in ai.prompts[1]


def test_desiste_depois_de_tres_respostas_ruins(tmp_path):
    with pytest.raises(ClipperError) as error:
        select(FakeAI(None, None, None), tmp_path)
    assert error.value.code == "ai_bad_answer"


@pytest.mark.parametrize("bad", [[verdict(1, 1, 9)], [], [verdict(1, 1, 3), verdict(1, 1, 3)],
                                 [verdict(1, 3, 3)], [verdict(1, 1, 3, note=11)]])  # fmt: skip
def test_leitura_final_nao_sai_do_candidato(tmp_path, bad):
    ai = FakeAI({"trechos": [clip(1, 3)]}, {"candidatos": bad}, {"candidatos": [verdict(1, 1, 3)]})
    result = select(ai, tmp_path)
    assert (result.clips[0].first, result.clips[0].last) == (1, 3) and len(ai.prompts) == 3


def test_queda_nao_paga_de_novo_o_que_ja_foi_respondido(tmp_path):
    first = {"trechos": [clip(1, 3)]}
    with pytest.raises(AIError):
        select(FakeAI(first, AIError("ai_limit", "limite")), tmp_path)
    ai = FakeAI({"candidatos": [verdict(1, 1, 3)]})
    assert len(select(ai, tmp_path).clips) == 1 and len(ai.prompts) == 1
    ai = FakeAI()
    assert len(select(ai, tmp_path).clips) == 1  # Tudo guardado: nenhuma chamada.


def test_para_antes_de_passar_do_teto(tmp_path):
    ai = FakeAI({"trechos": [clip(1, 3)]}, cost=0.35)
    with pytest.raises(ClipperError) as error:
        select(ai, tmp_path, ledger=Ledger(0.45))
    assert error.value.code == "budget_reached" and len(ai.prompts) == 1


def test_recusa_em_um_bloco_nao_derruba_o_resto(tmp_path):
    lines = phrases.build(words_for(3600))
    first = selector.split(lines)[1][0].id
    ai = FakeAI(
        AIError("ai_refused", "x"),
        {"trechos": [clip(first, first + 3)]},
        {"candidatos": [verdict(1, first, first + 3)]},
    )
    result = select(ai, tmp_path, 3600)
    assert len(result.clips) == 1 and "recusou" in result.note


class Speech(FakeEngine):
    def transcribe(self, audio, language):
        words = [
            {"text": f"p{i}.", "start": i * 0.25, "end": i * 0.25 + 0.2, "probability": 1.0}
            for i in range(int(len(audio) / 4000))
        ]
        yield {"text": "x", "words": words}


def test_api_fila_e_banco(settings, db, long_video):
    add(db, long_video)
    worker.run_one(settings, lambda name: Speech(), FakeAI())
    project = projects_id(db)
    with TestClient(create_app(settings), base_url="http://127.0.0.1") as client:
        url = f"/api/projects/{project}/selection"
        assert client.get(url).status_code == 404
        assert client.post(url, json={"model": "gpt"}).status_code == 422
        assert client.post(url, json={"budget_usd": 0}).status_code == 422
        assert client.post("/api/projects/nao/selection", json={}).status_code == 404
        job = client.post(url, json={"model": "sonnet", "budget_usd": 1}).json()
        assert job["ai"]["budget_usd"] == 1 and client.post(url, json={}).status_code == 409
        limit = AIError("ai_limit", "limite", 0.01)
        ai = FakeAI({"trechos": [clip(5, 100), clip(120, 220)]}, limit)
        worker.run_one(settings, lambda name: pytest.fail("não transcreve"), ai)
        job = client.get(f"/api/jobs/{job['id']}").json()
        assert (job["status"], job["error_code"]) == ("failed", "ai_limit")
        client.post(f"/api/jobs/{job['id']}/retry")
        ai = FakeAI({"candidatos": [verdict(2, 120, 220), verdict(1, 5, 100)]})
        worker.run_one(settings, lambda name: pytest.fail("não transcreve"), ai)
        job = client.get(f"/api/jobs/{job['id']}").json()
        assert job["status"] == "done"
        assert job["ai"]["spent_usd_estimate"] == pytest.approx(0.21)
        assert job["ai"]["estimate_usd"] > 0
        data = client.get(url).json()
        assert [c["position"] for c in data["clips"]] == [1, 2]
        assert data["clips"][0]["text"].startswith("p119.")
        assert data["scores_are_estimates"] and data["model"] == "sonnet"


def projects_id(db):
    return db.execute("SELECT id FROM projects").fetchone()[0]


def test_estimativa_acima_do_teto_nao_gasta_nada(settings, db, long_video):
    new = projects.NewProject("x", "file", str(long_video), "own", "", None)
    _, job = projects.create(db, new, jobs.SelectOrder("opus", 0.05))
    worker.run_one(settings, lambda name: Speech(), FakeAI())
    row = jobs.get(db, job)
    assert (row["status"], row["error_code"]) == ("failed", "over_budget")
    assert (
        re.search(r"US\$ \d+,\d\d", row["message"])
        and "." not in row["message"].split("US$")[1][:6]
    )
    assert row["ai_estimate_usd"] > 0.05 and selections.spent(db, job) == 0


def test_queda_durante_a_chamada_conta_no_gasto(settings, db, video):
    project, _ = projects.create(
        db, projects.NewProject("x", "file", str(video), "own", "", None),
        jobs.SelectOrder("opus", 1.0),
    )  # fmt: skip
    job = db.execute("SELECT id FROM jobs").fetchone()[0]
    selections.JobLedger(settings.db_path, job, "opus", 1.0).open("bloco 1", 0.3)
    assert selections.JobLedger(settings.db_path, job, "opus", 1.0).left() == pytest.approx(0.7)


@pytest.fixture
def fake_claude(tmp_path, monkeypatch):
    """Um programa no lugar do Claude Code, para conferir a conversa entre os processos."""
    script = tmp_path / "claude.py"

    def install(body):
        script.write_text(
            "import json,os,sys\nprompt=sys.stdin.buffer.read().decode('utf-8')\n" + body, "utf-8"
        )
        real = provider.process.run

        def run(args, **kw):
            return real([sys.executable, "-X", "utf8", str(script), *args[1:]], **kw)

        monkeypatch.setattr(provider.shutil, "which", lambda name: "claude")
        monkeypatch.setattr(provider.process, "run", run)
        return ClaudeCode(tmp_path / "ia")

    return install


def ask(ai, text="ação"):
    return ai.ask("opus", "sistema", text, prompts.FIND_SCHEMA, 1.0, lambda: None)


def test_claude_recebe_texto_sem_ferramentas_nem_chaves(fake_claude, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "segredo")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "outra")
    ai = fake_claude(
        "bad=[k for k in os.environ if k.startswith(('ANTHROPIC','CLAUDE'))]\n"
        "print(json.dumps({'subtype':'success','total_cost_usd':0.5,'structured_output':"
        "{'args':sys.argv[1:],'prompt':prompt,'bad':bad,'cwd':os.getcwd()}}))"
    )
    answer = ask(ai, "ação “longa”\n" * 20000)
    data = answer.data
    assert answer.cost_usd == 0.5 and data["bad"] == [] and data["cwd"].endswith("ia")
    assert data["prompt"] == "ação “longa”\n" * 20000
    assert data["args"][data["args"].index("--tools") + 1] == ""
    assert data["args"][data["args"].index("--setting-sources") + 1] == ""
    assert "--strict-mcp-config" in data["args"] and "--bare" not in data["args"]


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        ({"subtype": "error_max_budget_usd", "is_error": True}, "budget_reached"),
        ({"subtype": "success", "is_error": True, "api_error_status": 429}, "ai_limit"),
        ({"subtype": "success", "is_error": True, "result": "Not logged in · Please run /login"},
         "ai_unavailable"),
        ({"subtype": "error_max_structured_output_retries", "is_error": True}, "bad_format"),
        ({"subtype": "success", "is_error": True, "result": "overloaded"}, "ai_failed"),
    ],
)  # fmt: skip
def test_erros_do_claude_viram_mensagem_clara(fake_claude, reply, code):
    reply = json.dumps(reply | {"total_cost_usd": 0.02})
    with pytest.raises(AIError) as error:
        ask(fake_claude(f"print({reply!r}); sys.exit(1)"))
    assert error.value.code == code and error.value.cost_usd == 0.02


ACCESS = [
    {"subtype": "success", "is_error": True, "result": "Not logged in · Please run /login"},
    {"subtype": "success", "is_error": True, "api_error_status": 401},
    {"subtype": "success", "is_error": True, "result": "Invalid API key · Fix external API key"},
]


@pytest.mark.parametrize("reply", ACCESS)
def test_acesso_recusado_com_login_valido_aponta_a_atualizacao(fake_claude, reply):
    ai = fake_claude(
        "if sys.argv[1]=='auth': print('{\"loggedIn\": true}'); sys.exit(0)\n"
        f"print({json.dumps(reply | {'total_cost_usd': 0})!r}); sys.exit(1)"
    )
    with pytest.raises(AIError) as error:
        ask(ai)
    assert error.value.code == "ai_access_changed"
    assert "atualização" in error.value.message and "terminal" not in error.value.message


def test_opcao_que_sumiu_nao_vira_falha_de_internet(fake_claude):
    ai = fake_claude("print(\"error: unknown option '--tools'\", file=sys.stderr); sys.exit(1)")
    with pytest.raises(AIError) as error:
        ask(ai)
    assert error.value.code == "ai_outdated" and "atualização" in error.value.message


GOOD = {"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "max", "email": "a@b.c"}


@pytest.fixture
def checked(fake_claude):
    def run(status=GOOD, drop="", version="9.9.9 (Claude Code)"):
        shown = "\n".join(f"  {o}  texto" for o in provider.OPTIONS if o != drop)
        return fake_claude(
            f"a=sys.argv[1:]\nstatus={json.dumps(status)!r}\n"
            f"if a==['--version']: print({version!r}); sys.exit(0 if {bool(version)} else 1)\n"
            f"if a==['--help']: print({shown!r}); sys.exit(0)\n"
            "assert a==['auth','status','--json'], a\n"
            "print(status); sys.exit(0 if json.loads(status).get('loggedIn') else 1)"
        ).check()

    return run


def test_conferencia_do_claude_nao_gasta_ia_nem_mostra_o_email(checked):
    found = checked()
    assert (found.state, found.version) == ("ok", "9.9.9")
    assert "Max" in found.message and "a@b.c" not in str(found)


@pytest.mark.parametrize(
    ("change", "state", "text"),
    [
        ({"status": {"loggedIn": False, "authMethod": "none"}}, "off", "não está conectado"),
        ({"status": GOOD | {"authMethod": "api_key"}}, "warn", "cobrado"),
        ({"status": {}}, "warn", "login"),
        ({"drop": "--json-schema"}, "warn", "--json-schema"),
        ({"version": ""}, "off", "não abriu"),
    ],
)
def test_conferencia_do_claude_explica_o_problema(checked, change, state, text):
    found = checked(**change)
    assert found.state == state and text in found.message


def test_conferencia_sem_claude_e_todas_as_opcoes_usadas(tmp_path, monkeypatch, fake_claude):
    ai = fake_claude(
        "print(json.dumps({'type':'result','subtype':'success','structured_output':sys.argv[1:]}))"
    )
    used = set(ask(ai).data)
    pictures = ai.ask("opus", "s", "p", prompts.FIND_SCHEMA, 1.0, lambda: None, [b"x"]).data
    used |= set(pictures)
    assert {a for a in used if a.startswith("-") and a != "-p"} | {"--print"} == set(
        provider.OPTIONS
    )
    monkeypatch.setattr(provider.shutil, "which", lambda name: None)
    assert ClaudeCode(tmp_path).check().state == "off"


def test_sem_claude_instalado_fica_indisponivel(tmp_path, monkeypatch):
    monkeypatch.setattr(provider.shutil, "which", lambda name: None)
    with pytest.raises(AIError) as error:
        ask(ClaudeCode(tmp_path))
    assert error.value.code == "ai_unavailable"


def test_cancelar_fecha_a_chamada_pela_estimativa(settings, db, long_video):
    new = projects.NewProject("x", "file", str(long_video), "own", "", None)
    _, job = projects.create(db, new, jobs.SelectOrder("opus", 2))
    worker.run_one(settings, lambda name: Speech(), FakeAI(Cancelled()))
    assert jobs.get(db, job)["status"] == "cancelled"
    call = db.execute("SELECT status, cost_usd FROM ai_calls").fetchone()
    assert call["status"] == "failed" and call["cost_usd"] > 0


def test_video_sem_fala_ou_curto_nao_chama_a_ia(settings, db, video, tmp_path):
    class Silent(FakeEngine):
        def transcribe(self, audio, language):
            return iter(())

    new = projects.NewProject("x", "file", str(video), "own", "", None)
    project, job = projects.create(db, new, jobs.SelectOrder("opus", 2))
    worker.run_one(settings, lambda name: Silent(), FakeAI())
    assert jobs.get(db, job)["status"] == "done"
    data = selections.latest(db, project)
    assert data["clips"] == [] and "fala suficiente" in data["note"]
    ai = FakeAI()
    assert select(ai, tmp_path, 9).clips == [] and ai.prompts == []


def test_ajuste_invalido_tem_mensagem_clara(monkeypatch):
    monkeypatch.setenv("CLIPPER_AI_BUDGET_USD", "dois")
    with pytest.raises(ClipperError, match="CLIPPER_AI_BUDGET_USD"):
        load_settings()
