import re
import unicodedata

DOMINIO_EMAIL = "nimbus.dev"
_CARACTERE_FORA_DO_NOME = re.compile(r"[^a-z]")


def gerar_email(nome_completo: str) -> str:
    partes = [parte for parte in (_normalizar_parte(p) for p in nome_completo.split()) if parte]
    if len(partes) < 2:
        raise ValueError("o nome completo precisa ter ao menos primeiro e último nome")
    return f"{partes[0]}.{partes[-1]}@{DOMINIO_EMAIL}"


def _normalizar_parte(parte: str) -> str:
    decomposta = unicodedata.normalize("NFKD", parte.casefold())
    sem_acentos = "".join(caractere for caractere in decomposta if not unicodedata.combining(caractere))
    return _CARACTERE_FORA_DO_NOME.sub("", sem_acentos)
