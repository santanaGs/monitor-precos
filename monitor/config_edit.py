"""Alterações no config.toml feitas pelo bot do Telegram, preservando comentários e formatação."""
from __future__ import annotations

import os
import re
import shutil
import tempfile
from pathlib import Path

import tomlkit

from .config import Config, Cupom, Produto, load_config
from .filters import normalize
from .notifier import esc


class ErroComando(Exception):
    """Erro com mensagem pronta para responder ao usuário."""


def parse_valor(texto: str) -> float:
    """'280', '280,50', 'R$ 1.600', '1600.00' -> float"""
    s = texto.lower().replace("r$", "").strip()
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif not re.fullmatch(r"\d+\.\d{1,2}", s):
        s = s.replace(".", "")
    try:
        valor = float(s)
    except ValueError:
        raise ErroComando(f"“{esc(texto)}” não é um valor. Ex.: <code>280</code> ou <code>1.600,00</code>") from None
    if valor <= 0:
        raise ErroComando("O preço alvo precisa ser maior que zero.")
    return valor


def encontrar_produto(cfg: Config, busca: str) -> Produto:
    """Acha um produto pelo nome, aceitando um trecho ("gta", "switch")."""
    termo = normalize(busca)
    if not termo:
        raise ErroComando("Diga qual produto. Ex.: <code>gta</code>")
    exatos = [p for p in cfg.produtos if normalize(p.nome) == termo]
    candidatos = exatos or [p for p in cfg.produtos if termo in normalize(p.nome)]
    if len(candidatos) == 1:
        return candidatos[0]
    nomes = "\n".join(f"• {esc(p.nome)}" for p in (candidatos or cfg.produtos))
    if candidatos:
        raise ErroComando(f"Mais de um produto bate com “{esc(busca)}”. Seja mais específico:\n{nomes}")
    raise ErroComando(f"Nenhum produto com “{esc(busca)}”. Produtos monitorados:\n{nomes}")


def _salvar(path: Path, doc: tomlkit.TOMLDocument) -> Config:
    """Valida o novo conteúdo e só então substitui o arquivo, de uma vez (o monitor pode estar lendo)."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".config-", suffix=".toml")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(tomlkit.dumps(doc))
        cfg = load_config(Path(tmp))  # erro aqui = config inválido, o original fica intacto
        shutil.copyfile(path, path.with_suffix(".toml.bak"))
        os.replace(tmp, path)
        return cfg
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _bloco(doc: tomlkit.TOMLDocument, nome: str):
    for i, bloco in enumerate(doc["produtos"]):
        if bloco["nome"] == nome:
            return i, bloco
    raise ErroComando(f"Produto “{esc(nome)}” não está mais no config.toml.")


def mudar_alvo(path: Path, nome: str, valor: float) -> Config:
    doc = tomlkit.parse(path.read_text(encoding="utf-8"))
    _bloco(doc, nome)[1]["preco_alvo"] = float(valor)
    return _salvar(path, doc)


def adicionar_produto(path: Path, produto: Produto) -> Config:
    doc = tomlkit.parse(path.read_text(encoding="utf-8"))
    if any(normalize(b["nome"]) == normalize(produto.nome) for b in doc["produtos"]):
        raise ErroComando(f"Já existe um produto chamado “{esc(produto.nome)}”.")
    doc["produtos"][-1].add(tomlkit.nl())  # linha em branco entre os blocos
    bloco = tomlkit.table()
    for campo in ("nome", "busca", "preco_alvo", "tipo_preco", "preco_min", "preco_max",
                  "queda_minima_pct", "obrigatorias", "proibidas"):
        bloco[campo] = getattr(produto, campo)
    doc["produtos"].append(bloco)
    return _salvar(path, doc)


def remover_produto(path: Path, nome: str) -> Config:
    doc = tomlkit.parse(path.read_text(encoding="utf-8"))
    if len(doc["produtos"]) == 1:
        raise ErroComando("Esse é o único produto monitorado; precisa ficar pelo menos um.")
    del doc["produtos"][_bloco(doc, nome)[0]]
    return _salvar(path, doc)


def _cupons(doc: tomlkit.TOMLDocument) -> list[dict]:
    return [dict(c) for c in doc.get("cupons") or []]


def _gravar_cupons(doc: tomlkit.TOMLDocument, cupons: list[dict]) -> None:
    """Reescreve a lista inteira: assim ela sai sempre como blocos [[cupons]], ou some quando fica vazia."""
    if "cupons" in doc:
        del doc["cupons"]
    if cupons:
        lista = tomlkit.aot()
        for c in cupons:
            bloco = tomlkit.table()
            bloco.update(c)
            lista.append(bloco)
        doc.append("cupons", lista)


def adicionar_cupom(path: Path, cupom: Cupom) -> Config:
    """Cadastra o cupom; se já existe um com o mesmo código na mesma loja, substitui."""
    doc = tomlkit.parse(path.read_text(encoding="utf-8"))
    mesmo = lambda c: c["loja"] == cupom.loja and str(c["codigo"]).upper() == cupom.codigo.upper()
    novo = {campo: getattr(cupom, campo) for campo in ("loja", "codigo", "pct", "valor", "minimo", "ate")
            if getattr(cupom, campo) or campo in ("loja", "codigo")}
    _gravar_cupons(doc, [c for c in _cupons(doc) if not mesmo(c)] + [novo])
    return _salvar(path, doc)


def remover_cupom(path: Path, codigo: str) -> list[str]:
    """Remove os cupons com este código (de qualquer loja). Devolve as lojas de onde saiu."""
    doc = tomlkit.parse(path.read_text(encoding="utf-8"))
    cupons = _cupons(doc)
    lojas = [str(c["loja"]) for c in cupons if str(c["codigo"]).upper() == codigo.upper()]
    if not lojas:
        raise ErroComando(f"Nenhum cupom com o código “{esc(codigo)}”. Veja os cadastrados com /cupom.")
    _gravar_cupons(doc, [c for c in cupons if str(c["codigo"]).upper() != codigo.upper()])
    _salvar(path, doc)
    return lojas


def mudar_opcao(path: Path, chave: str, valor: int | bool) -> Config:
    """Muda uma opção geral (do topo do config.toml)."""
    doc = tomlkit.parse(path.read_text(encoding="utf-8"))
    if chave in doc:
        doc[chave] = valor
    else:  # config antigo: a opção entra antes dos [[produtos]], senão viraria campo do último produto
        doc.add(chave, valor)
    return _salvar(path, doc)
