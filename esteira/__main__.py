import json
import logging

import uvicorn

from esteira.config import obter_configuracoes

HOST = "127.0.0.1"


class FormatoJson(logging.Formatter):
    def format(self, registro: logging.LogRecord) -> str:
        dados = {
            "horario": self.formatTime(registro),
            "nivel": registro.levelname,
            "logger": registro.name,
            "mensagem": registro.getMessage(),
        }
        if registro.exc_info:
            dados["excecao"] = self.formatException(registro.exc_info)
        return json.dumps(dados, ensure_ascii=False)


def main() -> None:
    saida = logging.StreamHandler()
    saida.setFormatter(FormatoJson())
    logging.basicConfig(level=logging.INFO, handlers=[saida])
    uvicorn.run("esteira.api.app:app", host=HOST, port=obter_configuracoes().porta_api, log_config=None)


if __name__ == "__main__":
    main()
