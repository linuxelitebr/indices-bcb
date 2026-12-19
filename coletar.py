#!/usr/bin/env python3
"""Cópia diária de séries mensais públicas do SGS do Banco Central.

Pede cada série à API do SGS e grava sgs/<código>.json no mesmo formato da API
([{"data":"01/MM/AAAA","valor":"0.00"}, ...]), um mês por linha. Usa só a biblioteca padrão.

Uma série só é regravada quando todas as respostas dela vieram completas e conferidas, e quando
nenhum mês que já estava no arquivo sumiu. Se algo falhar, o arquivo anterior fica como está e o
script termina com erro, para o GitHub avisar por e-mail.

sgs/ultima-coleta.json guarda a hora (UTC) da última coleta conferida de cada série: muda a cada
execução boa, e quem lê os arquivos sabe por ela se a cópia parou.
"""

import json
import random
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

API = "https://api.bcb.gov.br/dados/serie"
USER_AGENT = "indices-bcb/1.0 (copia diaria de series publicas do SGS)"
# Código da série no SGS e primeiro mês guardado (AAAA-MM).
SERIES = {
    433: "2015-01",  # IPCA, variação mensal
    189: "2015-01",  # IGP-M, variação mensal
    188: "2015-01",  # INPC, variação mensal
    4390: "2015-01",  # Selic acumulada no mês
    29543: "2024-08",  # Taxa legal do art. 406 do Código Civil
}
MAX_MESES = 2000
MAX_BYTES = 512 * 1024
LIMITE_PERCENTUAL = 50
DATA = re.compile(r"^01/(0[1-9]|1[0-2])/(\d{4})$")
VALOR = re.compile(r"^-?\d{1,3}(\.\d{1,6})?$")
PASTA = Path(__file__).resolve().parent / "sgs"
ULTIMA = PASTA / "ultima-coleta.json"
HORA = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
# Tentativas de cada pedido e o intervalo aleatório entre elas, em segundos. Depois que um pedido
# esgota as tentativas, o Banco Central é dado como fora do ar nesta execução, e os pedidos
# seguintes têm uma tentativa só; a coleta seguinte tenta de novo. PRAZO é o tempo total, desde o
# início, em que ainda se espera para tentar de novo: passado dele, o pedido para ali e os
# seguintes têm uma tentativa só, para a execução caber no limite do workflow (60 minutos, com a
# conferência do Pages). O pior caso de um pedido, 20 tentativas de 30 s e 19 esperas de 60 s, é
# de 29 minutos.
TENTATIVAS = 20
ESPERA = (30, 60)
PRAZO = 35 * 60
TITULO = re.compile(rb"<title[^>]*>([^<]{1,200})", re.IGNORECASE)


class Falha(Exception):
    pass


class SemRedirecionamento(urllib.request.HTTPRedirectHandler):
    """A resposta vem do endereço pedido ou de nenhum outro."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise Falha(f"redirecionamento recusado (resposta {code})")


ABRIR = urllib.request.build_opener(SemRedirecionamento()).open


def janelas(inicio, hoje):
    """Janelas de no máximo 10 anos (o limite do SGS), de inicio (AAAA-MM) até hoje (AAAA-MM-DD)."""
    resultado = []
    de = f"{inicio}-01"
    while de <= hoje:
        ultimo_ano = int(de[:4]) + 9
        ate = min(f"{ultimo_ano}-12-31", hoje)
        resultado.append((de, ate))
        de = f"{ultimo_ano + 1}-01-01"
    return resultado


def dia_sgs(iso):
    return f"{iso[8:10]}/{iso[5:7]}/{iso[0:4]}"


def mes(data):
    return f"{data[6:10]}-{data[3:5]}"


def descrever(resposta, corpo):
    """Tipo e título de uma resposta que não é JSON, para o registro dizer o que veio."""
    tipo = resposta.headers.get("Content-Type", "sem tipo").split(";")[0].strip()[:60]
    achado = TITULO.search(corpo[:4096])
    if not achado:
        return f"tipo {tipo}"
    bruto = achado.group(1).decode("utf-8", errors="replace")
    titulo = re.sub(r"[^\w .,:()-]", "", bruto).strip()[:80]
    return f"tipo {tipo}, título {titulo!r}"


class Pedidos:
    """Pede ao SGS com novas tentativas, e lembra se o Banco Central já pareceu fora do ar."""

    def __init__(self, abrir=None, dormir=time.sleep, sortear=random.uniform, relogio=None):
        self.abrir = abrir or ABRIR
        self.dormir = dormir
        self.sortear = sortear
        self.relogio = relogio or time.monotonic
        self.inicio = self.relogio()
        self.fora_do_ar = False

    def tentar(self, pedido):
        """Uma tentativa: os dados, ou (motivo, vale tentar de novo)."""
        try:
            with self.abrir(pedido, timeout=30) as resposta:
                corpo = resposta.read(MAX_BYTES + 1)
                if len(corpo) > MAX_BYTES:
                    return None, ("resposta grande demais", False)
                try:
                    return json.loads(corpo), None
                except ValueError:
                    # Uma página no lugar dos dados (manutenção ou bloqueio passageiro).
                    return None, (f"resposta que não é JSON ({descrever(resposta, corpo)})", True)
        except urllib.error.HTTPError as erro:
            # 404: nenhum valor publicado na janela.
            if erro.code == 404:
                return [], None
            # Erros do servidor, excesso de pedidos e recusas podem passar; os outros 4xx, não.
            return None, (f"resposta {erro.code}", erro.code >= 500 or erro.code in (403, 408, 429))
        except (urllib.error.URLError, TimeoutError, ConnectionError) as erro:
            return None, (f"sem resposta ({type(erro).__name__})", True)

    def baixar(self, codigo, de, ate):
        url = (
            f"{API}/bcdata.sgs.{codigo}/dados?formato=json"
            f"&dataInicial={dia_sgs(de)}&dataFinal={dia_sgs(ate)}"
        )
        pedido = urllib.request.Request(
            url, headers={"Accept": "application/json", "User-Agent": USER_AGENT}
        )
        vezes = 1 if self.fora_do_ar else TENTATIVAS
        for tentativa in range(1, vezes + 1):
            dados, problema = self.tentar(pedido)
            if problema is None:
                if tentativa > 1:
                    print(f"{codigo}: a tentativa {tentativa} deu certo")
                return dados
            motivo, de_novo = problema
            if not de_novo:
                raise Falha(motivo)
            espera = round(self.sortear(*ESPERA))
            sem_tempo = self.relogio() - self.inicio + espera > PRAZO
            if tentativa == vezes or sem_tempo:
                self.fora_do_ar = True
                limite = ", no fim do tempo da coleta" if tentativa < vezes else ""
                plural = "s" if tentativa > 1 else ""
                raise Falha(f"{motivo}, em {tentativa} tentativa{plural}{limite}")
            print(f"{codigo}: tentativa {tentativa} falhou ({motivo}); outra em {espera} s")
            self.dormir(espera)
        raise Falha("sem resposta")


def conferir(lista):
    """Os meses de uma resposta, ou Falha se ela não tiver o formato esperado."""
    if not isinstance(lista, list) or len(lista) > MAX_MESES:
        raise Falha("resposta fora do formato")
    meses = []
    for item in lista:
        if not isinstance(item, dict):
            raise Falha("resposta fora do formato")
        data, valor = item.get("data"), item.get("valor")
        if not isinstance(data, str) or not DATA.match(data):
            raise Falha("data fora do formato")
        if not isinstance(valor, str) or not VALOR.match(valor):
            raise Falha("valor fora do formato")
        if abs(float(valor)) > LIMITE_PERCENTUAL:
            raise Falha("valor fora dos limites")
        meses.append({"data": data, "valor": valor})
    return meses


def coletar(codigo, inicio, hoje, pedidos):
    meses = []
    for de, ate in janelas(inicio, hoje):
        meses += conferir(pedidos.baixar(codigo, de, ate))
    competencias = [mes(m["data"]) for m in meses]
    if not meses:
        raise Falha("nenhum mês na resposta")
    if competencias != sorted(set(competencias)):
        raise Falha("meses fora de ordem ou repetidos")
    if competencias[0] < inicio or competencias[-1] > hoje[:7]:
        raise Falha("mês fora do período pedido")
    return meses


def texto(meses):
    linhas = ",\n".join(json.dumps(m, separators=(",", ":")) for m in meses)
    return f"[\n{linhas}\n]\n"


def ultimas():
    """As horas guardadas de cada série; um arquivo ilegível começa de novo."""
    try:
        guardadas = json.loads(ULTIMA.read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(guardadas, dict):
        return {}
    return {
        codigo: hora
        for codigo, hora in guardadas.items()
        if codigo in {str(c) for c in SERIES} and isinstance(hora, str) and HORA.match(hora)
    }


def main():
    PASTA.mkdir(exist_ok=True)
    agora = datetime.now(ZoneInfo("UTC"))
    hoje = agora.astimezone(ZoneInfo("America/Sao_Paulo")).date().isoformat()
    horas = ultimas()
    pedidos = Pedidos()
    falhas = 0
    for codigo, inicio in SERIES.items():
        arquivo = PASTA / f"{codigo}.json"
        try:
            meses = coletar(codigo, inicio, hoje, pedidos)
            if arquivo.exists():
                try:
                    antes = {mes(m["data"]) for m in json.loads(arquivo.read_text())}
                except (ValueError, TypeError, KeyError):
                    # Uma edição à mão que quebrou o arquivo: ele fica como está, para ser corrigido.
                    raise Falha("o arquivo atual não pode ser lido; corrija-o à mão") from None
                if not antes <= {mes(m["data"]) for m in meses}:
                    raise Falha("a resposta não traz meses que já estavam guardados")
            novo = texto(meses)
            if not arquivo.exists() or arquivo.read_text() != novo:
                arquivo.write_text(novo)
            horas[str(codigo)] = agora.strftime("%Y-%m-%dT%H:%M:%SZ")
            ultimo = meses[-1]
            print(f"{codigo}: {len(meses)} meses, o último {mes(ultimo['data'])}: {ultimo['valor']}")
        except Falha as erro:
            falhas += 1
            print(f"{codigo}: falhou ({erro}); o arquivo anterior fica como está")
    linhas = ",\n".join(
        f"{json.dumps(str(c))}:{json.dumps(horas[str(c)])}" for c in SERIES if str(c) in horas
    )
    ULTIMA.write_text(f"{{\n{linhas}\n}}\n")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
