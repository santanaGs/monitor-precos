import shutil
from datetime import datetime, timedelta

import pytest

from monitor import bot
from monitor.config import ROOT, load_config
from monitor.models import Offer
from monitor.storage import Storage

from .test_mensagens import html_ok


@pytest.fixture
def cfg_path(tmp_path):
    """Cópia do config.example.toml, com um produto extra de nome parecido."""
    path = tmp_path / "config.toml"
    shutil.copyfile(ROOT / "config.example.toml", path)
    with open(path, "a", encoding="utf-8") as f:
        f.write('\n[[produtos]]\nnome = "Teste & Cia"\nbusca = "teste"\npreco_alvo = 50.0\n'
                'obrigatorias = ["teste"]\n')
    return path


@pytest.fixture
def db(tmp_path):
    s = Storage(tmp_path / "precos.db")
    yield s
    s.close()


def _r(texto, db, path, **kw):
    return bot.responder(texto, db, path, **kw).texto


def nomes(path):
    return [p.nome for p in load_config(path).produtos]


def test_ajuda_e_desconhecido(db, cfg_path):
    for texto in ("/ajuda", "/start", "/ajuda@MeuBot_bot", "/xyz", "oi"):
        html_ok(_r(texto, db, cfg_path))
    assert "/precos" in _r("/ajuda", db, cfg_path)


def test_alvo_muda_config_preservando_comentarios(db, cfg_path):
    antes = cfg_path.read_text(encoding="utf-8")
    resposta = _r("/alvo gta 280,50", db, cfg_path)
    html_ok(resposta)
    assert "R$ 280,50" in resposta
    gta = next(p for p in load_config(cfg_path).produtos if p.nome.startswith("GTA"))
    assert gta.preco_alvo == 280.50
    depois = cfg_path.read_text(encoding="utf-8")
    assert depois.count("#") == antes.count("#")
    assert cfg_path.with_suffix(".toml.bak").read_text(encoding="utf-8") == antes


def test_alvo_sem_valor_lista_alvos(db, cfg_path):
    resposta = _r("/alvo", db, cfg_path)
    html_ok(resposta)
    assert "Alvos atuais" in resposta and "Teste &amp; Cia" in resposta


@pytest.mark.parametrize("comando", ["/alvo gta abc", "/alvo gta 0", "/alvo playstation 300", "/remover"])
def test_erros_nao_mudam_config(db, cfg_path, comando):
    antes = cfg_path.read_text(encoding="utf-8")
    html_ok(_r(comando, db, cfg_path))
    assert cfg_path.read_text(encoding="utf-8") == antes


def test_produto_ambiguo(db, cfg_path):
    resposta = _r("/remover t", db, cfg_path)  # "t" está em vários nomes
    html_ok(resposta)
    assert "Mais de um" in resposta
    assert len(nomes(cfg_path)) == 3


def test_remover(db, cfg_path):
    html_ok(_r("/remover cia", db, cfg_path))
    assert nomes(cfg_path) == ["Nintendo Switch OLED", "GTA 6 (PS5, mídia física)"]
    _r("/remover gta", db, cfg_path)
    resposta = _r("/remover switch", db, cfg_path)  # último produto fica
    assert "único produto" in resposta
    assert nomes(cfg_path) == ["Nintendo Switch OLED"]


def test_pausar_e_retomar(db, cfg_path):
    html_ok(_r("/pausar 2d", db, cfg_path))
    ate = db.pausado_ate()
    assert ate and timedelta(days=1, hours=23) < ate - datetime.now() <= timedelta(days=2)
    assert "pausados" in _r("/precos", db, cfg_path)
    assert "de volta" in _r("/retomar", db, cfg_path)
    assert db.pausado_ate() is None
    assert "já estavam" in _r("/retomar", db, cfg_path)
    assert "⚠️" in _r("/pausar amanha", db, cfg_path)


def test_precos_usa_ultima_coleta(db, cfg_path):
    velho = datetime.now() - timedelta(hours=3)
    db.salvar([Offer(loja="Amazon", titulo="t", url="https://a/1", preco_pix=250.0, preco=250.0,
                     produto="GTA 6 (PS5, mídia física)", coletado_em=velho)])
    db.salvar([Offer(loja="Amazon", titulo="t", url="https://a/2", preco_pix=417.57, preco=417.57,
                     produto="GTA 6 (PS5, mídia física)")])
    resposta = _r("/precos", db, cfg_path)
    html_ok(resposta)
    assert "R$ 417,57" in resposta  # preço atual, não o mínimo de 3h atrás
    assert "Menor já visto: R$ 250,00" in resposta
    assert "Ainda não foi coletado" in resposta  # Switch e Teste sem dados neste banco


@pytest.mark.parametrize("texto,valor", [("280", 280.0), ("280,50", 280.5), ("R$ 1.600", 1600.0),
                                         ("1600.00", 1600.0), ("1.600,99", 1600.99)])
def test_parse_valor(texto, valor):
    assert bot.parse_valor(texto) == valor


def test_monitor_respeita_pausa(tmp_path, monkeypatch, gta):
    """Pausado: o monitor coleta e grava, mas não envia nem marca alertas como enviados."""
    from monitor import main
    from monitor.config import Config

    enviados = []
    monkeypatch.setattr(main, "send_telegram", lambda *a, **k: enviados.append(a[2]) or True)
    barato = Offer(loja="Amazon", titulo="t", url="https://a/1", preco_pix=200.0, preco=200.0, produto=gta.nome)
    monkeypatch.setattr(main, "coletar", lambda produto, lojas, status=None, cupons=None: ([barato], []))
    cfg = Config(produtos=[gta], lojas=[], resumo_diario=False, telegram_token="x", telegram_chat_id="1",
                 db_path=tmp_path / "p.db")

    s = Storage(cfg.db_path)
    s.pausar(datetime.now() + timedelta(hours=1))
    s.close()
    main.executar(cfg, dry_run=False)
    assert enviados == []

    s = Storage(cfg.db_path)
    assert s.menor_preco_historico(gta.nome) == 200.0  # gravou mesmo pausado
    s.pausar(None)
    s.close()
    main.executar(cfg, dry_run=False)
    assert any("ABAIXO DO ALVO" in t for t in enviados)  # depois da pausa o alerta sai


# ---------------------------------------------------------------- /add


def _ofertas_falsas(_termo):
    def o(titulo, pix, parcelado=None, loja="Amazon"):
        return Offer(loja=loja, titulo=titulo, url=f"https://x/{len(titulo)}{pix}", preco_pix=pix,
                     preco_parcelado=parcelado, parcelas=10 if parcelado else None)
    return [
        o("Grand Theft Auto VI - Xbox Series X", 399.0, 429.0),
        o("Jogo GTA 6 Xbox Series Mídia Física", 379.0, loja="Kabum"),
        o("GTA VI Xbox Código Digital", 299.0),
        o("Capa Controle Xbox GTA 6", 49.0),           # fora da faixa de preço
        o("Grand Theft Auto VI - PlayStation 5", 417.0),  # outra plataforma
        o("GTA 6 Xbox Usado", 250.0),                  # proibida padrão
    ]


@pytest.fixture
def conversa(monkeypatch, db, cfg_path):
    monkeypatch.setattr(bot, "buscar_em_todas", lambda lojas: _ofertas_falsas)
    monkeypatch.setattr(bot, "_conversa", None)

    def falar(texto):
        resposta = bot.responder(texto, db, cfg_path, avisar=avisos.append)
        html_ok(resposta.texto)
        return resposta
    avisos: list[str] = []
    falar.avisos = avisos
    return falar


def test_obrigatorias_automaticas():
    from monitor.novo_produto import obrigatorias_de
    assert obrigatorias_de("GTA 6 para Xbox") == [["gta", "grand theft auto"], ["6", "vi"], "xbox"]
    assert obrigatorias_de("AirPods Pro 2") == ["airpods", "pro", ["2", "ii"]]
    assert obrigatorias_de("Mouse sem fio Logitech MX") == ["mouse", ["sem fio", "wireless"], "logitech", "mx"]
    assert obrigatorias_de("fone de ouvido sem fio") == [
        ["fone de ouvido", "fone", "headphone", "headset"], ["sem fio", "wireless"]]


def test_add_fluxo_completo(conversa, cfg_path):
    assert "O que você quer monitorar" in conversa("/add").texto
    assert "preço alvo" in conversa("gta 6 xbox").texto
    r = conversa("350")
    assert r.botoes and len(r.botoes) == 2
    previa = conversa("💰 À vista/PIX")
    assert conversa.avisos and "Pesquisando" in conversa.avisos[0]
    assert "6 anúncios encontrados, <b>3</b> passaram" in previa.texto  # xbox x2 + digital
    assert previa.botoes == ["✅ Salvar", "❌ Cancelar"]

    previa = conversa("digital, código")  # exclui o código digital
    assert "<b>2</b> passaram" in previa.texto and "Código Digital" not in previa.texto
    fim = conversa("✅ Salvar")
    assert "adicionado" in fim.texto and fim.botoes is None
    assert bot._conversa is None

    novo = next(p for p in load_config(cfg_path).produtos if p.nome == "gta 6 xbox")
    assert novo.preco_alvo == 350.0 and novo.tipo_preco == "avista"
    assert novo.preco_min == 175.0 and novo.preco_max == 1400.0
    assert "digital" in novo.proibidas and "usado" in novo.proibidas
    assert "\n\n[[produtos]]\nnome = \"gta 6 xbox\"" in cfg_path.read_text(encoding="utf-8")


def test_add_parcelado_com_nome_direto(conversa, cfg_path):
    assert "preço alvo" in conversa("/add gta 6 xbox").texto
    conversa("400")
    previa = conversa("parcelado")
    assert "<b>1</b> passaram" in previa.texto  # só o anúncio com parcelamento sem juros
    conversa("salvar")
    assert any(p.tipo_preco == "parcelado" for p in load_config(cfg_path).produtos if p.nome == "gta 6 xbox")


def test_add_cancelar_e_erros(conversa, cfg_path):
    antes = cfg_path.read_text(encoding="utf-8")
    conversa("/add")
    assert "Já monitoro" in conversa("Nintendo Switch OLED").texto
    conversa("gta 6 xbox")
    assert "⚠️" in conversa("barato").texto        # valor inválido: continua na etapa do alvo
    assert "Comparar" in conversa("350").texto
    assert "Escolha" in conversa("talvez").texto
    assert "/precos" in conversa("/ajuda").texto    # outros comandos funcionam no meio da conversa
    assert "cancelado" in conversa("/cancelar").texto
    assert "Não entendi" in conversa("350").texto   # conversa acabou
    assert cfg_path.read_text(encoding="utf-8") == antes
    assert "nada em andamento" in conversa("/cancelar").texto


# ---------------------------------------------------------------- /status


def test_coletar_registra_status_por_loja(monkeypatch, gta, switch):
    from monitor import main
    from monitor.scrapers.base import LojaDesativada

    def scraper(loja):
        def buscar(termo):
            if loja == "quebrada":
                raise TimeoutError()
            if loja == "desligada":
                raise LojaDesativada("faltam credenciais")
            if loja == "vazia":
                return []
            return [Offer(loja="Boa", titulo="Grand Theft Auto VI PS5", url="u", preco_pix=400.0)]
        return buscar

    monkeypatch.setattr(main, "get_scraper", scraper)
    status = {}
    for produto in (gta, switch):
        main.coletar(produto, ["boa", "quebrada", "desligada", "vazia"], status)
    assert status["boa"] == {"anuncios": 2, "erros": [], "desativada": None}
    assert status["quebrada"]["erros"] == ["GTA 6 (PS5, mídia física): TimeoutError",
                                           "Nintendo Switch OLED: TimeoutError"]
    assert status["desligada"]["desativada"] == "faltam credenciais"
    assert status["vazia"]["anuncios"] == 0


def test_status(db, cfg_path, monkeypatch):
    assert "ainda não rodou" in _r("/status", db, cfg_path)

    db.salvar_status({
        "kabum": {"anuncios": 247, "erros": [], "desativada": None},
        "amazon": {"anuncios": 0, "erros": ["GTA: TimeoutError"], "desativada": None},
        "carrefour": {"anuncios": 0, "erros": [], "desativada": None},
        "mercadolivre": {"anuncios": 0, "erros": [], "desativada": "sem credenciais"},
    })
    texto = _r("/status", db, cfg_path)
    html_ok(texto)
    assert "✅ Última verificação" in texto and "agora há pouco" in texto
    assert "✅ Kabum: 247 anúncios" in texto
    assert "❌ Amazon: erro em 1 busca(s)" in texto
    assert "⚠️ Carrefour: nenhum anúncio" in texto
    assert "⏸️ Mercado Livre: desativada" in texto
    assert "▫️ Americanas: ainda não verificada" in texto
    assert "🔔 Alertas ligados" in texto

    # monitor parado há 3 horas
    velho = (datetime.now() - timedelta(hours=3)).isoformat()
    db.set_meta("status_execucao", '{"quando": "%s", "lojas": {}}' % velho)
    texto = _r("/status", db, cfg_path)
    assert "⚠️ Última verificação" in texto and "há 3h00" in texto and "PC pode ter ficado desligado" in texto


# ---------------------------------------------------------------- /proximo


def test_horario_do_resumo():
    agora = datetime(2026, 12, 1, 17, 51)
    proxima = datetime(2026, 12, 1, 18, 5)
    # já saiu hoje: amanhã, na primeira verificação depois das 9h
    assert bot.horario_do_resumo(proxima, 9, True, agora) == datetime(2026, 12, 2, 9, 5)
    # ainda não saiu e já passou das 9h: sai na próxima verificação
    assert bot.horario_do_resumo(proxima, 9, False, agora) == proxima
    # de madrugada: hoje às 9h e pouco
    cedo = datetime(2026, 12, 1, 6, 10)
    assert bot.horario_do_resumo(datetime(2026, 12, 1, 6, 35), 9, False, cedo) == datetime(2026, 12, 1, 9, 5)
    # verificação cai exatamente às 9h
    assert bot.horario_do_resumo(datetime(2026, 12, 1, 8, 0), 9, False, cedo) == datetime(2026, 12, 1, 9, 0)


def test_proximo(db, cfg_path, monkeypatch):
    daqui_a_pouco = datetime.now().replace(second=0, microsecond=0) + timedelta(minutes=12)
    monkeypatch.setattr(bot, "proxima_verificacao", lambda: daqui_a_pouco)
    db.set_meta("ultimo_resumo", datetime.now().date().isoformat())
    texto = _r("/proximo", db, cfg_path)
    html_ok(texto)
    assert f"Próxima verificação: <b>" in texto and f"{daqui_a_pouco:%H:%M}" in texto
    assert "Próximo resumo diário" in texto and "amanhã" in texto
    assert "aprox." not in texto

    # sem acesso à tarefa agendada: estima pela última execução
    monkeypatch.setattr(bot, "proxima_verificacao", lambda: None)
    assert "Não consegui saber" in _r("/quando", db, cfg_path)
    db.salvar_status({})
    assert "(aprox.)" in _r("/quando", db, cfg_path)

    db.pausar(datetime.now() + timedelta(hours=2))
    assert "pausadas" in _r("/proximo", db, cfg_path)


def test_frequencia(db, cfg_path):
    texto = _r("/frequencia", db, cfg_path)
    html_ok(texto)
    assert "só alertas" in texto  # o exemplo vem com intervalo_precos = 0
    assert bot.responder("/frequencia", db, cfg_path).botoes

    html_ok(_r("/frequencia 2h", db, cfg_path))
    assert load_config(cfg_path).intervalo_precos == 120
    assert "a cada 2h" in _r("/frequencia", db, cfg_path)
    assert "# De quanto em quanto tempo" in cfg_path.read_text(encoding="utf-8")  # comentários preservados

    _r("/frequencia 1d", db, cfg_path)
    assert load_config(cfg_path).intervalo_precos == 1440
    _r("/frequencia alertas", db, cfg_path)
    assert load_config(cfg_path).intervalo_precos == 0

    assert "mínimo" in _r("/frequencia 10m", db, cfg_path)
    _r("/frequencia 45", db, cfg_path)  # sem unidade = minutos
    assert load_config(cfg_path).intervalo_precos == 45
    _r("/frequencia alertas", db, cfg_path)
    assert "⚠️" in _r("/frequencia toda hora", db, cfg_path)
    assert load_config(cfg_path).intervalo_precos == 0


def test_frequencia_em_config_antigo(db, tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('lojas = ["kabum"]\n\n[[produtos]]\nnome = "X"\nbusca = "x"\npreco_alvo = 10.0\n',
                    encoding="utf-8")
    _r("/frequencia 6h", db, path)
    cfg = load_config(path)
    assert cfg.intervalo_precos == 360 and len(cfg.produtos) == 1


def test_hora_de_enviar_precos():
    from dataclasses import replace
    from monitor.main import hora_de_enviar_precos
    cfg = load_config(ROOT / "config.example.toml")
    agora = datetime(2026, 12, 1, 20, 35, 25)
    assert not hora_de_enviar_precos(replace(cfg, intervalo_precos=0), None, agora)
    a_cada_30 = replace(cfg, intervalo_precos=30)
    assert hora_de_enviar_precos(a_cada_30, None, agora)
    assert hora_de_enviar_precos(a_cada_30, "2026-12-01T20:05:58", agora)  # 29,5 min: dentro da folga
    a_cada_2h = replace(cfg, intervalo_precos=120)
    assert not hora_de_enviar_precos(a_cada_2h, "2026-12-01T19:05:00", agora)
    assert hora_de_enviar_precos(a_cada_2h, "2026-12-01T18:35:30", agora)


def test_proximo_mostra_envio_de_precos(db, cfg_path, monkeypatch):
    proxima = datetime.now().replace(second=0, microsecond=0) + timedelta(minutes=10)
    monkeypatch.setattr(bot, "proxima_verificacao", lambda: proxima)
    assert "Próximo envio dos menores preços" not in _r("/proximo", db, cfg_path)
    _r("/frequencia 2h", db, cfg_path)
    db.set_meta("ultimo_envio_precos", (proxima - timedelta(minutes=10)).isoformat(timespec="seconds"))
    texto = _r("/proximo", db, cfg_path)
    html_ok(texto)
    esperado = bot.primeira_verificacao_apos(proxima, proxima + timedelta(minutes=105))
    assert "Próximo envio dos menores preços" in texto and f"{esperado:%H:%M}" in texto and "a cada 2h" in texto


def test_frequencia_mudou_e_sempre(db, cfg_path):
    texto = _r("/frequencia mudou", db, cfg_path)
    html_ok(texto)
    assert load_config(cfg_path).so_com_mudanca and "desligado" in texto  # exemplo vem com intervalo 0
    _r("/frequencia 2h", db, cfg_path)
    assert "algum preço mudar" in _r("/frequencia", db, cfg_path)
    texto = _r("/frequencia sempre", db, cfg_path)
    assert not load_config(cfg_path).so_com_mudanca and "desligado" not in texto


def test_enviar_precos_so_com_mudanca(tmp_path, gta):
    from dataclasses import replace
    from monitor.main import enviar_precos
    cfg = replace(load_config(ROOT / "config.example.toml"), intervalo_precos=30, so_com_mudanca=True)
    s = Storage(tmp_path / "p.db")
    enviados = []

    def enviar(texto, **_kw):
        enviados.append(texto)
        return True

    blocos = [(gta, [("Amazon", 280.0, "https://a.com/1")], None, [])]
    enviar_precos(s, cfg, blocos, enviar, False)
    assert len(enviados) == 1  # primeiro envio sempre sai
    hora = s.get_meta("ultimo_envio_precos")
    enviar_precos(s, cfg, blocos, enviar, False)
    assert len(enviados) == 1 and s.get_meta("ultimo_envio_precos") == hora  # igual: pula
    enviar_precos(s, cfg, [(gta, [("Amazon", 270.0, "https://a.com/1")], None, [])], enviar, False)
    assert len(enviados) == 2 and "⬇️ −R$ 10,00" in enviados[-1]
    enviar_precos(s, replace(cfg, so_com_mudanca=False), [(gta, [("Amazon", 270.0, "u")], None, [])], enviar, False)
    assert len(enviados) == 3  # "sempre": manda mesmo igual

    # uma loja que falhou nesta verificação não conta como mudança, e não volta como 🆕
    duas = [(gta, [("Amazon", 270.0, "u"), ("Kabum", 300.0, "k")], None, [])]
    enviar_precos(s, cfg, duas, enviar, False)
    assert len(enviados) == 4  # Kabum é nova: muda
    enviar_precos(s, cfg, [(gta, [("Amazon", 270.0, "u")], None, ["kabum: TimeoutError"])], enviar, False)
    assert len(enviados) == 4  # Kabum não respondeu: nada mudou
    enviar_precos(s, cfg, duas, enviar, False)
    assert len(enviados) == 4  # Kabum voltou com o mesmo preço: nada mudou
    enviar_precos(s, cfg, [(gta, [("Amazon", 270.0, "u")], None, [])], enviar, False)
    assert len(enviados) == 5  # Kabum respondeu sem o produto: isso é mudança
    enviar_precos(s, cfg, duas, enviar, False)
    assert len(enviados) == 6 and "🆕" in enviados[-1]  # e quando ele volta, é novo de verdade
    vazia = [(gta, [("Amazon", 270.0, "u")], None, ["kabum: busca sem nenhum resultado (layout mudou?)"])]
    enviar_precos(s, cfg, vazia, enviar, False)
    assert len(enviados) == 7  # busca vazia não é erro: a Kabum saiu, isso é mudança
    s.close()
