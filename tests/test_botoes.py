from dataclasses import replace

from monitor import bot, mensagens
from monitor.models import Offer
from monitor.novo_produto import Resposta

from .test_bot import _r, cfg_path, db  # noqa: F401 (fixtures)

TOKEN = "123456789:" + "A" * 35


def oferta(**kw):
    return Offer(loja="Amazon", titulo="t", url="https://a.com/dp/1", preco_pix=280.0, preco=280.0, **kw)


def test_botoes_alerta(gta):
    teclado = mensagens.botoes_alerta(oferta(), gta)
    assert teclado[0] == [{"text": "🛒 Ver oferta", "url": "https://a.com/dp/1"}]
    acoes = [b["callback_data"] for b in teclado[1]]
    assert acoes == [f"/grafico {gta.nome}", "/pausar 24h"]
    assert all(a.startswith(bot.COMANDOS_DE_BOTAO) for a in acoes)


def test_callback_data_cabe_em_64_bytes(gta):
    longo = replace(gta, nome="Ação ç" * 30)  # acentos: 2 bytes cada em UTF-8
    (acao, _pausar) = mensagens.botoes_alerta(oferta(), longo)[1]
    dados = acao["callback_data"]
    assert len(dados.encode("utf-8")) <= 64 and dados.startswith("/grafico Ação")
    dados.encode("utf-8").decode("utf-8")  # não corta um caractere no meio


def test_botoes_precos(gta, switch):
    blocos = [(switch, [("Americanas", 1898.96, "https://am/1", None), ("Amazon", 1899.0, "https://a/2", None)],
               None, []),
              (gta, [], None, [])]  # produto sem oferta: sem botão
    assert mensagens.botoes_precos(blocos) == [
        [{"text": f"🛒 {switch.nome} · R$ 1.898,96", "url": "https://am/1"}]]
    muitos = [(replace(gta, nome=f"Produto {i}"), [("Kabum", 10.0, f"https://k/{i}")], None, [])
              for i in range(12)]
    assert len(mensagens.botoes_precos(muitos)) == mensagens.MAX_BOTOES_PRODUTOS


def test_precos_tem_botoes(db, cfg_path):  # noqa: F811
    from monitor.config import load_config
    gta = next(p for p in load_config(cfg_path).produtos if "GTA" in p.nome)
    db.salvar([replace(oferta(), produto=gta.nome)])
    resposta = bot.responder("/precos", db, cfg_path)
    assert resposta.inline == [[{"text": f"🛒 {gta.nome} · R$ 280,00", "url": "https://a.com/dp/1"}]]


class Cfg:
    telegram_chat_id, telegram_token, db_path = "111", TOKEN, ":memory:"


def _botao(dados, chat=111):
    return {"callback_query": {"id": "cb1", "data": dados, "message": {"chat": {"id": chat}}}}


def _espionar(monkeypatch):
    chamadas = {"respondeu": [], "confirmou": [], "enviou": []}
    monkeypatch.setattr(bot, "responder", lambda texto, *a, **k: chamadas["respondeu"].append(texto)
                        or Resposta("ok", inline=[[{"text": "x", "url": "https://x"}]]))
    monkeypatch.setattr(bot, "answer_callback", lambda tok, cid: chamadas["confirmou"].append(cid))
    monkeypatch.setattr(bot, "send_telegram", lambda tok, chat, txt, **k: chamadas["enviou"].append(k))
    return chamadas


def test_botao_roda_comando_permitido(monkeypatch):
    c = _espionar(monkeypatch)
    bot._processar(_botao("/pausar 24h"), Cfg())
    assert c["respondeu"] == ["/pausar 24h"] and c["confirmou"] == ["cb1"]
    assert c["enviou"] == [{"reply_markup": {"inline_keyboard": [[{"text": "x", "url": "https://x"}]]}}]


def test_botao_de_outro_chat_ou_comando_nao_permitido(monkeypatch):
    c = _espionar(monkeypatch)
    bot._processar(_botao("/pausar 24h", chat=999), Cfg())  # outro chat: ignora tudo
    bot._processar(_botao("/remover gta"), Cfg())  # comando fora da lista dos botões
    bot._processar(_botao(None), Cfg())
    assert c["respondeu"] == [] and c["enviou"] == []
    assert c["confirmou"] == ["cb1"]  # só o do chat autorizado tira o "carregando" do botão


def test_alerta_do_monitor_vai_com_botoes(tmp_path, monkeypatch, gta):
    from monitor import main
    from monitor.config import Config

    enviados = []
    monkeypatch.setattr(main, "send_telegram", lambda *a, **k: enviados.append((a[2], a[5] if len(a) > 5 else None))
                        or True)
    barato = replace(oferta(), produto=gta.nome)
    monkeypatch.setattr(main, "coletar", lambda produto, lojas, status=None, cupons=None: ([barato], []))
    cfg = Config(produtos=[gta], lojas=[], resumo_diario=False, telegram_token="x", telegram_chat_id="1",
                 db_path=tmp_path / "p.db", intervalo_precos=30)
    main.executar(cfg, dry_run=False)  # 1ª vez: "Monitorando", alerta de alvo e envio de preços
    markups = [m for _t, m in enviados]
    assert all(m and m["inline_keyboard"] for m in markups) and len(markups) == 3
