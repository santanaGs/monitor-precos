"""Conversa do /add: monta um produto novo passo a passo, testando o filtro nas lojas antes de salvar."""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

from .config import Produto, load_config
from .config_edit import adicionar_produto, parse_valor
from .filters import normalize, preco_valido
from .models import Offer
from .notifier import esc, fmt_brl

log = logging.getLogger(__name__)

EXPIRA_EM = 15 * 60  # segundos sem resposta até a conversa ser esquecida
MAX_NOME = 80  # caracteres; o nome vira busca nas lojas e aparece em todas as mensagens
BOTAO_PIX, BOTAO_PARCELADO = "💰 À vista/PIX", "💳 Parcelado sem juros"
BOTAO_SALVAR, BOTAO_CANCELAR = "✅ Salvar", "❌ Cancelar"
PALAVRAS_IGNORADAS = {"de", "da", "do", "das", "dos", "para", "pra", "com", "e", "o", "a", "os", "as", "em", "no", "na"}
# termos que os anúncios escrevem de mais de um jeito (a chave pode ter mais de uma palavra)
SINONIMOS = {
    "ps5": ["ps5", "playstation 5"], "ps4": ["ps4", "playstation 4"], "ps3": ["ps3", "playstation 3"],
    "playstation": ["playstation", "ps"], "gta": ["gta", "grand theft auto"],
    "tv": ["tv", "televisao", "smart tv"], "pc": ["pc", "computador"],
    "sem fio": ["sem fio", "wireless"], "wireless": ["wireless", "sem fio"],
    "fone de ouvido": ["fone de ouvido", "fone", "headphone", "headset"],
    "notebook": ["notebook", "laptop"], "celular": ["celular", "smartphone"],
}
_MAX_PALAVRAS_SINONIMO = max(len(k.split()) for k in SINONIMOS)
ROMANOS = {"1": "i", "2": "ii", "3": "iii", "4": "iv", "5": "v", "6": "vi", "7": "vii", "8": "viii", "9": "ix", "10": "x"}
PROIBIDAS_PADRAO = ["usado", "usada", "seminovo", "seminova", "recondicionado", "recondicionada",
                    "vitrine", "mostruario", "defeito", "retirada de pecas"]
# faixa plausível em volta do alvo: descarta acessórios baratos e anúncios absurdos
FAIXA_MIN, FAIXA_MAX = 0.5, 4.0


@dataclass
class Resposta:
    texto: str
    botoes: list[str] | None = None  # teclado de resposta rápida no Telegram
    foto: bytes | None = None  # PNG; o texto vira a legenda
    inline: list[list[dict]] | None = None  # botões embaixo da mensagem (links ou comandos)


Busca = Callable[[str], list[Offer]]  # termo -> ofertas de todas as lojas


def obrigatorias_de(busca: str) -> list[str | list[str]]:
    """'gta 6 ps5' -> [['gta', 'grand theft auto'], ['6', 'vi'], ['ps5', 'playstation 5']]
    'mouse sem fio' -> ['mouse', ['sem fio', 'wireless']]"""
    palavras = normalize(busca).split()
    regras: list[str | list[str]] = []
    i = 0
    while i < len(palavras):
        # tenta primeiro a expressão mais longa que tenha sinônimo ("fone de ouvido" antes de "fone")
        for n in range(min(_MAX_PALAVRAS_SINONIMO, len(palavras) - i), 0, -1):
            trecho = " ".join(palavras[i:i + n])
            if trecho in SINONIMOS:
                regras.append(SINONIMOS[trecho])
                i += n
                break
        else:
            palavra = palavras[i]
            i += 1
            if palavra in PALAVRAS_IGNORADAS:
                continue
            regras.append([palavra, ROMANOS[palavra]] if palavra in ROMANOS else palavra)
    return regras


def _palavras(texto: str) -> list[str]:
    return [p.strip() for p in re.split(r"[,;\n]", texto) if p.strip()]


@dataclass
class ConversaAdd:
    config_path: Path
    buscar: Busca
    etapa: str = "nome"
    busca: str = ""
    preco_alvo: float = 0.0
    tipo_preco: str = "avista"
    ofertas: list[Offer] = field(default_factory=list)
    proibidas: list[str] = field(default_factory=lambda: list(PROIBIDAS_PADRAO))
    atualizada_em: float = field(default_factory=time.monotonic)

    @property
    def expirada(self) -> bool:
        return time.monotonic() - self.atualizada_em > EXPIRA_EM

    def produto(self) -> Produto:
        return Produto(
            nome=self.busca, busca=self.busca, preco_alvo=self.preco_alvo, tipo_preco=self.tipo_preco,
            preco_min=round(self.preco_alvo * FAIXA_MIN, 2), preco_max=round(self.preco_alvo * FAIXA_MAX, 2),
            obrigatorias=obrigatorias_de(self.busca), proibidas=self.proibidas,
        )

    def iniciar(self, args: str) -> Resposta:
        if args.strip():
            return self.responder(args)
        return Resposta("🆕 <b>Novo produto</b>\nO que você quer monitorar? Escreva como pesquisaria na loja.\n"
                        "Ex.: <code>gta 6 xbox</code>, <code>airpods pro 2</code>\n\n<i>/cancelar para desistir</i>")

    @property
    def terminou(self) -> bool:
        return self.etapa == "fim"

    def responder(self, texto: str, avisar: Callable[[str], None] = lambda t: None) -> Resposta:
        """Processa a resposta da etapa atual (avisar manda uma mensagem intermediária, ex.: "pesquisando...")."""
        self.atualizada_em = time.monotonic()
        return getattr(self, f"_etapa_{self.etapa}")(texto.strip(), avisar)

    def _etapa_nome(self, texto: str, _avisar) -> Resposta:
        if not obrigatorias_de(texto):
            return Resposta("Escreva o nome do produto. Ex.: <code>gta 6 xbox</code>")
        if len(texto) > MAX_NOME:
            return Resposta(f"Nome muito longo (máx. {MAX_NOME} caracteres). "
                            "Use só as palavras que identificam o produto.")
        nomes = [normalize(p.nome) for p in load_config(self.config_path).produtos]
        if normalize(texto) in nomes:
            return Resposta(f"Já monitoro “{esc(texto)}”. Escreva outro nome, ou use /alvo para mudar o alvo dele.")
        self.busca, self.etapa = texto, "alvo"
        return Resposta(f"🎯 Qual o preço alvo para <b>{esc(texto)}</b>? Ex.: <code>300</code>")

    def _etapa_alvo(self, texto: str, _avisar) -> Resposta:
        self.preco_alvo = parse_valor(texto)
        self.etapa = "tipo"
        return Resposta("Comparar o alvo com qual preço?", [BOTAO_PIX, BOTAO_PARCELADO])

    def _etapa_tipo(self, texto: str, avisar) -> Resposta:
        t = normalize(texto)
        if "parcel" in t:
            self.tipo_preco = "parcelado"
        elif "vista" in t or "pix" in t:
            self.tipo_preco = "avista"
        else:
            return Resposta("Escolha uma das opções:", [BOTAO_PIX, BOTAO_PARCELADO])
        avisar(f"🔎 Pesquisando “{esc(self.busca)}” nas lojas, isso leva alguns segundos...")
        self.ofertas = self.buscar(self.busca)
        self.etapa = "revisar"
        return self._previa()

    def _etapa_revisar(self, texto: str, _avisar) -> Resposta:
        t = normalize(texto)
        if "salvar" in t:
            produto = self.produto()
            adicionar_produto(self.config_path, produto)
            self.etapa = "fim"
            return Resposta(
                f"✅ <b>{esc(produto.nome)}</b> adicionado!\n"
                f"Alvo {fmt_brl(produto.preco_alvo)} ({produto.descricao_preco}). "
                f"A primeira verificação sai em até 30 minutos.\n\n"
                f"<i>Para ajustar o filtro com mais detalhe, edite o bloco dele no config.toml.</i>")
        if "cancelar" in t:
            self.etapa = "fim"
            return Resposta("Ok, nada foi adicionado.")
        self.proibidas += [p for p in _palavras(texto) if normalize(p) not in map(normalize, self.proibidas)]
        return self._previa()

    def _previa(self) -> Resposta:
        produto = self.produto()
        validas = sorted(
            (replace(o, preco=p) for o in self.ofertas if (p := preco_valido(o, produto)) is not None),
            key=lambda o: o.preco,
        )
        linhas = [f"🔎 <b>{esc(produto.nome)}</b> · {len(self.ofertas)} anúncios encontrados, "
                  f"<b>{len(validas)}</b> passaram no filtro"]
        for o in validas[:6]:
            titulo = o.titulo if len(o.titulo) <= 60 else o.titulo[:59] + "…"
            linhas.append(f"• {fmt_brl(o.preco)} · {esc(o.loja)} — {esc(titulo)}")
        if not validas:
            linhas.append("\n⚠️ Nenhum anúncio passou. O nome pode estar específico demais, "
                          "ou o alvo longe dos preços reais (aceito de "
                          f"{fmt_brl(produto.preco_min)} a {fmt_brl(produto.preco_max)}).")
        linhas += ["", f"<i>Palavras que excluem anúncios: {esc(', '.join(self.proibidas))}</i>", "",
                   "Tem anúncio errado na lista? Mande palavras para excluir, separadas por vírgula "
                   "(ex.: <code>capa, digital</code>). Ou toque em Salvar."]
        return Resposta("\n".join(linhas), [BOTAO_SALVAR, BOTAO_CANCELAR])


def buscar_em_todas(lojas: list[str]) -> Busca:
    """Busca o termo em todas as lojas ativas, ignorando as que falharem."""
    from .scrapers import fechar_recursos, get_scraper
    from .scrapers.base import LojaDesativada

    def buscar(termo: str) -> list[Offer]:
        ofertas: list[Offer] = []
        try:
            for loja in lojas:
                try:
                    ofertas += get_scraper(loja)(termo)
                except LojaDesativada:
                    pass
                except Exception:
                    log.exception("Falha na loja %s durante o /add", loja)
        finally:
            fechar_recursos()  # o bot continua vivo: não deixa o navegador aberto
        return ofertas

    return buscar

