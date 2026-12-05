import hashlib
from typing import Protocol
from urllib.parse import quote

from esteira.sistemas.cliente import ClienteSistemas, FalhaDefinitiva

CONTA_EMAIL = "conta"


class Adaptador(Protocol):
    sistema: str

    async def conceder(self, email: str, recurso: str) -> str: ...

    async def listar_concedidos(self, email: str, candidatos: list[str]) -> list[str]: ...

    async def revogar(self, email: str, recurso: str) -> str: ...


def _segmento(valor: str) -> str:
    return quote(valor, safe="@")


def _falha_inesperada(sistema: str, operacao: str, status: int) -> FalhaDefinitiva:
    return FalhaDefinitiva(f"{sistema}: resposta inesperada {status} em {operacao}")


class AdaptadorEmail:
    """Recusa duplicado com 409: a repetição de uma criação já aplicada é reconhecida como sucesso."""

    sistema = "email"

    def __init__(self, cliente: ClienteSistemas) -> None:
        self._cliente = cliente

    async def conceder(self, email: str, recurso: str) -> str:
        resposta = await self._cliente.requisitar(self.sistema, "POST", "/email/contas", corpo={"email": email})
        if resposta.status_code == 201:
            return "criado"
        if resposta.status_code == 409:
            return "ja_existia"
        raise _falha_inesperada(self.sistema, "criar_conta", resposta.status_code)

    async def listar_concedidos(self, email: str, candidatos: list[str]) -> list[str]:
        resposta = await self._cliente.requisitar(self.sistema, "GET", "/email/contas")
        return [CONTA_EMAIL] if email in resposta.json()["contas"] else []

    async def revogar(self, email: str, recurso: str) -> str:
        resposta = await self._cliente.requisitar(self.sistema, "DELETE", f"/email/contas/{_segmento(email)}")
        if resposta.status_code == 204:
            return "removido"
        if resposta.status_code == 404:
            return "nao_encontrado"
        raise _falha_inesperada(self.sistema, "remover_conta", resposta.status_code)


class AdaptadorGithub:
    """PUT e DELETE já são idempotentes no GitHub interno."""

    sistema = "github"

    def __init__(self, cliente: ClienteSistemas) -> None:
        self._cliente = cliente

    async def conceder(self, email: str, recurso: str) -> str:
        caminho = f"/github/times/{_segmento(recurso)}/membros/{_segmento(email)}"
        resposta = await self._cliente.requisitar(self.sistema, "PUT", caminho)
        if resposta.status_code != 200:
            raise _falha_inesperada(self.sistema, "adicionar_membro", resposta.status_code)
        return "ja_existia" if resposta.json().get("ja_era_membro") else "criado"

    async def listar_concedidos(self, email: str, candidatos: list[str]) -> list[str]:
        concedidos = []
        for time in candidatos:
            resposta = await self._cliente.requisitar(self.sistema, "GET", f"/github/times/{_segmento(time)}/membros")
            if email in resposta.json()["membros"]:
                concedidos.append(time)
        return concedidos

    async def revogar(self, email: str, recurso: str) -> str:
        caminho = f"/github/times/{_segmento(recurso)}/membros/{_segmento(email)}"
        resposta = await self._cliente.requisitar(self.sistema, "DELETE", caminho)
        if resposta.status_code != 204:
            raise _falha_inesperada(self.sistema, "remover_membro", resposta.status_code)
        return "removido"


class AdaptadorChat:
    """O chat duplica a cada POST; a Idempotency-Key derivada do pedido torna a repetição inofensiva."""

    sistema = "chat"

    def __init__(self, cliente: ClienteSistemas, pedido_id: str) -> None:
        self._cliente = cliente
        self._pedido_id = pedido_id

    def chave_idempotencia(self, email: str, canal: str) -> str:
        return hashlib.sha256(f"{self._pedido_id}:{canal}:{email}".encode()).hexdigest()

    async def conceder(self, email: str, recurso: str) -> str:
        resposta = await self._cliente.requisitar(
            self.sistema,
            "POST",
            f"/chat/canais/{_segmento(recurso)}/membros",
            corpo={"email": email},
            cabecalhos={"Idempotency-Key": self.chave_idempotencia(email, recurso)},
        )
        if resposta.status_code == 201:
            return "criado"
        if resposta.status_code == 200:
            return "ja_existia"
        raise _falha_inesperada(self.sistema, "adicionar_membro", resposta.status_code)

    async def listar_concedidos(self, email: str, candidatos: list[str]) -> list[str]:
        concedidos = []
        for canal in candidatos:
            resposta = await self._cliente.requisitar(self.sistema, "GET", f"/chat/canais/{_segmento(canal)}/membros")
            if any(registro["email"] == email for registro in resposta.json()["registros"]):
                concedidos.append(canal)
        return concedidos

    async def revogar(self, email: str, recurso: str) -> str:
        caminho = f"/chat/canais/{_segmento(recurso)}/membros/{_segmento(email)}"
        resposta = await self._cliente.requisitar(self.sistema, "DELETE", caminho)
        if resposta.status_code != 204:
            raise _falha_inesperada(self.sistema, "remover_membro", resposta.status_code)
        return "removido"


class AdaptadorNuvem:
    """A nuvem duplica a cada POST e não aceita chave de idempotência.

    Toda tentativa de atribuição relê as atribuições da pessoa antes de escrever. Assim, uma escrita
    anterior que gravou e respondeu erro é encontrada na leitura e não é repetida. Isso depende de
    um único pedido por vez escrevendo para a mesma pessoa, premissa do enunciado.
    """

    sistema = "nuvem"

    def __init__(self, cliente: ClienteSistemas) -> None:
        self._cliente = cliente

    async def _atribuicoes(self, email: str) -> list[dict[str, str]]:
        resposta = await self._cliente.requisitar(self.sistema, "GET", "/nuvem/papeis", parametros={"email": email})
        return [a for a in resposta.json()["atribuicoes"] if a["email"] == email]

    async def conceder(self, email: str, recurso: str) -> str:
        if any(a["papel"] == recurso for a in await self._atribuicoes(email)):
            return "ja_existia"
        resposta = await self._cliente.requisitar(
            self.sistema, "POST", "/nuvem/papeis", corpo={"email": email, "papel": recurso}
        )
        if resposta.status_code != 201:
            raise _falha_inesperada(self.sistema, "atribuir_papel", resposta.status_code)
        return "criado"

    async def listar_concedidos(self, email: str, candidatos: list[str]) -> list[str]:
        return [f"{a['papel']}#{a['id']}" for a in await self._atribuicoes(email)]

    async def revogar(self, email: str, recurso: str) -> str:
        _, id_atribuicao = recurso.rsplit("#", 1)
        resposta = await self._cliente.requisitar(self.sistema, "DELETE", f"/nuvem/papeis/{_segmento(id_atribuicao)}")
        if resposta.status_code == 204:
            return "removido"
        if resposta.status_code == 404:
            return "nao_encontrado"
        raise _falha_inesperada(self.sistema, "remover_atribuicao", resposta.status_code)
