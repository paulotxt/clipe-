"""Provedores de IA. O Clipper não lê nem guarda credencial: usa o Claude Code já conectado."""

import base64
import json
import os
import shutil
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from app.core import process
from app.core.errors import ClipperError

# Dólares por milhão de tokens (entrada, saída), tabela de 10/12/2026. Só para a estimativa.
PRICES = {"opus": (4.0, 20.0), "sonnet": (2.0, 10.0), "haiku": (0.10, 0.50)}
MODEL_IDS = {
    "opus": "claude-opus-5-6",
    "sonnet": "claude-sonnet-5-6",
    "haiku": "claude-haiku-5-5",
}
EFFORT = "medium"
TIMEOUT = 20 * 60


@dataclass(frozen=True)
class Answer:
    data: Any  # None: a IA respondeu fora do formato.
    cost_usd: float


class AIError(ClipperError):
    """Falha de uma chamada, com o que ela já consumiu."""

    def __init__(self, code: str, message: str, cost_usd: float = 0.0) -> None:
        super().__init__(code, message, 502)
        self.cost_usd = cost_usd


class Provider(Protocol):
    def ask(
        self,
        model: str,
        system: str,
        prompt: str,
        schema: dict[str, Any],
        budget_usd: float,
        check_cancel: Callable[[], None],
        images: Sequence[bytes] = (),
    ) -> Answer: ...


def _environment() -> dict[str, str]:
    """Sem chaves da Anthropic, para nunca cobrar na API; sem herdar outra sessão do Claude."""
    return {
        key: value
        for key, value in os.environ.items()
        if key.upper() == "CLAUDE_CONFIG_DIR" or not key.upper().startswith(("ANTHROPIC", "CLAUDE"))
    }


class ClaudeCode:
    def __init__(self, folder: Path) -> None:
        self._folder = folder  # Pasta neutra: o Claude não encontra instruções de outro projeto.

    def ask(
        self,
        model: str,
        system: str,
        prompt: str,
        schema: dict[str, Any],
        budget_usd: float,
        check_cancel: Callable[[], None],
        images: Sequence[bytes] = (),
    ) -> Answer:
        # No Windows, um claude.cmd passaria os argumentos pelo cmd.exe, que os altera.
        exe = shutil.which("claude.exe" if sys.platform == "win32" else "claude")
        if exe is None:
            raise AIError(
                "ai_unavailable",
                "IA indisponível: não encontrei o Claude Code neste computador. "
                "Instale, entre na sua conta e retome.",
            )
        self._folder.mkdir(parents=True, exist_ok=True)
        args = [exe, "-p", "--model", MODEL_IDS[model], "--effort", EFFORT]
        args += ["--system-prompt", system, "--json-schema", json.dumps(schema)]
        args += ["--tools", "", "--setting-sources", "", "--strict-mcp-config"]
        args += ["--disable-slash-commands", "--no-session-persistence"]
        args += ["--max-budget-usd", f"{budget_usd:.4f}"]
        if images:  # Imagem só entra pelo formato em linhas, que também muda a saída.
            args += ["--input-format", "stream-json", "--output-format", "stream-json", "--verbose"]
            prompt = _message(prompt, images)
        else:
            args += ["--output-format", "json"]
        try:
            out = process.run(
                args,
                check_cancel=check_cancel,
                timeout=TIMEOUT,
                stdin=prompt,
                env=_environment(),
                cwd=self._folder,
            )
        except process.ProcessFailed as exc:
            raise _explain(_parse(exc.stdout), str(exc)) from exc
        result = _parse(out)
        if result.get("is_error") or result.get("subtype") != "success":
            raise _explain(result, out)
        if result.get("stop_reason") == "refusal":
            raise AIError("ai_refused", "A IA recusou analisar este conteúdo.", _cost(result))
        return Answer(result.get("structured_output"), _cost(result))


def _message(prompt: str, images: Sequence[bytes]) -> str:
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for image in images:
        data = base64.b64encode(image).decode()
        source = {"type": "base64", "media_type": "image/jpeg", "data": data}
        content.append({"type": "image", "source": source})
    message = {"type": "user", "message": {"role": "user", "content": content}}
    return json.dumps(message) + "\n"


def _parse(text: str) -> dict[str, Any]:
    """O resultado: a saída inteira ou, no formato em linhas, a linha do tipo `result`."""
    for part in (text, *reversed(text.splitlines())):
        try:
            data = json.loads(part)
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("type", "result") == "result":
            return data
    return {}


def _cost(result: dict[str, Any]) -> float:
    return float(result.get("total_cost_usd") or 0)


def _explain(result: dict[str, Any], detail: str) -> AIError:
    cost = _cost(result)
    subtype = str(result.get("subtype") or "")
    text = str(result.get("result") or detail).lower()
    if "max_budget" in subtype:
        return AIError(
            "budget_reached",
            "A análise parou no teto de gasto. Aumente o teto e rode de novo.",
            cost,
        )
    if "structured_output" in subtype:
        return AIError("bad_format", "A IA respondeu fora do formato.", cost)
    if result.get("api_error_status") == 429 or "limit reached" in text or "hit your" in text:
        return AIError(
            "ai_limit",
            "O limite do seu plano do Claude acabou por agora. O que já foi analisado está salvo: "
            "espere o limite voltar e retome.",
            cost,
        )
    if result.get("api_error_status") in (401, 403) or "/login" in text or "not logged" in text:
        return AIError(
            "ai_unavailable",
            'IA indisponível: o Claude Code não está conectado. Rode "claude" no terminal, '
            "entre na sua conta e retome.",
            cost,
        )
    return AIError("ai_failed", "A IA não respondeu. Confira a internet e retome.", cost)
