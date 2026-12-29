class ClipperError(Exception):
    """Erro previsto. A mensagem vai para o usuário e diz o que fazer."""

    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


class Cancelled(Exception):
    """O usuário cancelou a tarefa."""
