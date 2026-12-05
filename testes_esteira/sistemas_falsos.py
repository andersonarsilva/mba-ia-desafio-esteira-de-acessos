import json
from typing import Any

import httpx


class SistemasFalsos:
    """Imita os sistemas da Nimbus, inclusive falhas que gravam e respondem erro."""

    def __init__(self) -> None:
        self.contas: set[str] = set()
        self.times: dict[str, set[str]] = {}
        self.canais: dict[str, list[dict[str, str]]] = {}
        self.chaves_chat: dict[tuple[str, str], dict[str, str]] = {}
        self.papeis: list[dict[str, str]] = []
        self.falhas: dict[str, list[str]] = {}
        self.duplicados = 0
        self._seq = 0

    def falhar(self, sistema: str, *modos: str) -> None:
        self.falhas[sistema] = list(modos)

    def tratar(self, requisicao: httpx.Request) -> httpx.Response:
        partes = requisicao.url.path.strip("/").split("/")
        sistema = partes[0]
        if requisicao.method != "GET" and self.falhas.get(sistema):
            modo = self.falhas[sistema].pop(0)
            if modo == "indisponivel":
                return httpx.Response(503)
            if modo == "transporte":
                raise httpx.ConnectError("caiu")
            self._aplicar(requisicao, partes)
            return httpx.Response(504)
        return self._aplicar(requisicao, partes)

    def _aplicar(self, requisicao: httpx.Request, partes: list[str]) -> httpx.Response:
        corpo: dict[str, Any] = json.loads(requisicao.content) if requisicao.content else {}
        metodo, sistema = requisicao.method, partes[0]
        if sistema == "email":
            if metodo == "GET":
                return httpx.Response(200, json={"contas": sorted(self.contas)})
            if metodo == "POST":
                if corpo["email"] in self.contas:
                    return httpx.Response(409, json={"erro": "conta já existe"})
                self.contas.add(corpo["email"])
                return httpx.Response(201, json=corpo)
            if partes[2] not in self.contas:
                return httpx.Response(404)
            self.contas.discard(partes[2])
            return httpx.Response(204)
        if sistema == "github":
            membros = self.times.setdefault(partes[2], set())
            if metodo == "GET":
                return httpx.Response(200, json={"membros": sorted(membros)})
            if metodo == "PUT":
                ja_era = partes[4] in membros
                membros.add(partes[4])
                return httpx.Response(200, json={"ja_era_membro": ja_era})
            membros.discard(partes[4])
            return httpx.Response(204)
        if sistema == "chat":
            registros = self.canais.setdefault(partes[2], [])
            if metodo == "GET":
                return httpx.Response(200, json={"registros": registros})
            if metodo == "POST":
                chave = requisicao.headers.get("Idempotency-Key")
                if chave and (partes[2], chave) in self.chaves_chat:
                    return httpx.Response(200, json=self.chaves_chat[(partes[2], chave)])
                if any(r["email"] == corpo["email"] for r in registros):
                    self.duplicados += 1
                registro = {"email": corpo["email"]}
                registros.append(registro)
                if chave:
                    self.chaves_chat[(partes[2], chave)] = registro
                return httpx.Response(201, json=registro)
            self.canais[partes[2]] = [r for r in registros if r["email"] != partes[4]]
            return httpx.Response(204)
        if metodo == "GET":
            email = requisicao.url.params.get("email")
            return httpx.Response(200, json={"atribuicoes": [a for a in self.papeis if a["email"] == email]})
        if metodo == "POST":
            if any(a["email"] == corpo["email"] and a["papel"] == corpo["papel"] for a in self.papeis):
                self.duplicados += 1
            self._seq += 1
            self.papeis.append({"id": f"atr-{self._seq}", **corpo})
            return httpx.Response(201)
        antes = len(self.papeis)
        self.papeis = [a for a in self.papeis if a["id"] != partes[2]]
        return httpx.Response(204 if len(self.papeis) < antes else 404)
