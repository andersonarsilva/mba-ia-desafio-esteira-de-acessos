import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

Situacao = Literal["aguardando_resposta", "concluido", "falhou"]
JSONObjeto = dict[str, object]

SCHEMA = """
CREATE TABLE IF NOT EXISTS pedidos (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    situacao TEXT NOT NULL,
    pendencia TEXT,
    pedido TEXT,
    acessos TEXT NOT NULL,
    criado_em TEXT NOT NULL,
    atualizado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS trilha (
    pedido_id TEXT NOT NULL REFERENCES pedidos(id),
    seq INTEGER NOT NULL,
    horario TEXT NOT NULL,
    etapa TEXT NOT NULL,
    detalhe TEXT NOT NULL,
    PRIMARY KEY (pedido_id, seq)
);
CREATE TABLE IF NOT EXISTS operacoes (
    pedido_id TEXT NOT NULL REFERENCES pedidos(id),
    sistema TEXT NOT NULL,
    recurso TEXT NOT NULL,
    acao TEXT NOT NULL,
    status TEXT NOT NULL,
    detalhe TEXT NOT NULL,
    UNIQUE (pedido_id, sistema, recurso, acao)
);
"""


class RegistroPedido(BaseModel):
    pedido_id: str
    session_id: str
    situacao: Situacao
    pendencia: JSONObjeto | None
    pedido: JSONObjeto | None
    acessos: JSONObjeto
    criado_em: str
    atualizado_em: str


class EntradaTrilha(BaseModel):
    seq: int
    horario: str
    etapa: str
    detalhe: JSONObjeto


class Operacao(BaseModel):
    pedido_id: str
    sistema: str
    recurso: str
    acao: str
    status: str
    detalhe: JSONObjeto


def agora_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def abrir_banco(caminho: Path) -> sqlite3.Connection:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    conexao = sqlite3.connect(caminho, check_same_thread=False)
    conexao.row_factory = sqlite3.Row
    conexao.execute("PRAGMA foreign_keys = ON")
    criar_schema(conexao)
    return conexao


def criar_schema(conexao: sqlite3.Connection) -> None:
    with conexao:
        conexao.executescript(SCHEMA)


def salvar_pedido(conexao: sqlite3.Connection, registro: RegistroPedido) -> None:
    with conexao:
        conexao.execute(
            """
            INSERT INTO pedidos (id, session_id, situacao, pendencia, pedido, acessos, criado_em, atualizado_em)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                situacao = excluded.situacao,
                pendencia = excluded.pendencia,
                pedido = excluded.pedido,
                acessos = excluded.acessos,
                atualizado_em = excluded.atualizado_em
            """,
            (
                registro.pedido_id,
                registro.session_id,
                registro.situacao,
                _serializar_opcional(registro.pendencia),
                _serializar_opcional(registro.pedido),
                json.dumps(registro.acessos, ensure_ascii=False),
                registro.criado_em,
                registro.atualizado_em,
            ),
        )


def obter_pedido(conexao: sqlite3.Connection, pedido_id: str) -> RegistroPedido | None:
    linha = conexao.execute("SELECT * FROM pedidos WHERE id = ?", (pedido_id,)).fetchone()
    if linha is None:
        return None
    return RegistroPedido(
        pedido_id=linha["id"],
        session_id=linha["session_id"],
        situacao=linha["situacao"],
        pendencia=_desserializar_opcional(linha["pendencia"]),
        pedido=_desserializar_opcional(linha["pedido"]),
        acessos=json.loads(linha["acessos"]),
        criado_em=linha["criado_em"],
        atualizado_em=linha["atualizado_em"],
    )


def adicionar_trilha(conexao: sqlite3.Connection, pedido_id: str, etapa: str, detalhe: JSONObjeto) -> None:
    with conexao:
        conexao.execute(
            """
            INSERT INTO trilha (pedido_id, seq, horario, etapa, detalhe)
            VALUES (?, (SELECT COALESCE(MAX(seq), 0) + 1 FROM trilha WHERE pedido_id = ?), ?, ?, ?)
            """,
            (pedido_id, pedido_id, agora_iso(), etapa, json.dumps(detalhe, ensure_ascii=False)),
        )


def listar_trilha(conexao: sqlite3.Connection, pedido_id: str) -> list[EntradaTrilha]:
    linhas = conexao.execute(
        "SELECT seq, horario, etapa, detalhe FROM trilha WHERE pedido_id = ? ORDER BY seq",
        (pedido_id,),
    ).fetchall()
    return [
        EntradaTrilha(seq=linha["seq"], horario=linha["horario"], etapa=linha["etapa"], detalhe=json.loads(linha["detalhe"]))
        for linha in linhas
    ]


def registrar_operacao(
    conexao: sqlite3.Connection,
    pedido_id: str,
    sistema: str,
    recurso: str,
    acao: str,
    status: str,
    detalhe: JSONObjeto,
) -> None:
    with conexao:
        conexao.execute(
            """
            INSERT INTO operacoes (pedido_id, sistema, recurso, acao, status, detalhe)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(pedido_id, sistema, recurso, acao) DO UPDATE SET
                status = excluded.status,
                detalhe = excluded.detalhe
            """,
            (pedido_id, sistema, recurso, acao, status, json.dumps(detalhe, ensure_ascii=False)),
        )


def obter_operacao(
    conexao: sqlite3.Connection,
    pedido_id: str,
    sistema: str,
    recurso: str,
    acao: str,
) -> Operacao | None:
    linha = conexao.execute(
        "SELECT * FROM operacoes WHERE pedido_id = ? AND sistema = ? AND recurso = ? AND acao = ?",
        (pedido_id, sistema, recurso, acao),
    ).fetchone()
    if linha is None:
        return None
    return Operacao(
        pedido_id=linha["pedido_id"],
        sistema=linha["sistema"],
        recurso=linha["recurso"],
        acao=linha["acao"],
        status=linha["status"],
        detalhe=json.loads(linha["detalhe"]),
    )


def _serializar_opcional(valor: JSONObjeto | None) -> str | None:
    return None if valor is None else json.dumps(valor, ensure_ascii=False)


def _desserializar_opcional(texto: str | None) -> JSONObjeto | None:
    return None if texto is None else json.loads(texto)


def listar_operacoes(conexao: sqlite3.Connection, pedido_id: str) -> list[Operacao]:
    linhas = conexao.execute(
        "SELECT * FROM operacoes WHERE pedido_id = ? ORDER BY rowid",
        (pedido_id,),
    ).fetchall()
    return [
        Operacao(
            pedido_id=linha["pedido_id"],
            sistema=linha["sistema"],
            recurso=linha["recurso"],
            acao=linha["acao"],
            status=linha["status"],
            detalhe=json.loads(linha["detalhe"]),
        )
        for linha in linhas
    ]


def listar_pedidos_por_situacao(conexao: sqlite3.Connection, situacao: Situacao) -> list[str]:
    linhas = conexao.execute("SELECT id FROM pedidos WHERE situacao = ?", (situacao,)).fetchall()
    return [linha["id"] for linha in linhas]
