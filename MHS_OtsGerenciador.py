# -*- coding: utf-8 -*-
"""Gerenciador de OTS: copiar One Touch Settings entre estilos abertos (abas), dentro do mesmo estilo ou a partir de um arquivo .sty,
trocar dois OTS de lugar e copiar só algumas partes (Right 1, Right 2, Right 3, Left) de um OTS.

Cada OTS é uma trilha MIDI independente dentro da seção OTSc do estilo (ver MHS_Ots), então copiar um OTS inteiro é trocar os bytes da
trilha, sem tradução nenhuma. Copiar só algumas partes troca, na trilha de destino, os eventos dessas partes pelos da origem; o que não
é de parte nenhuma (cabeçalho, fim de trilha) e as partes não marcadas continuam como estavam.

A primeira metade deste arquivo é a lógica (sem janela, testável); a segunda é a janela (GerenciadorOtsDialog), aberta com a tecla E
dentro da janela dos One Touch Settings (Ctrl+Shift+O)."""
import copy

import MHS_Ots as O

QTD_PADRAO = 4


# ------------------------------------------------------------------------------------------------------ lógica
def secao_do_dados(raw_casm_data):
    """Seção OTSc de um 'raw_casm_data' (o CASM e o que vem depois dele): (Secao ou None, fim do CASM). Sem CASM: (None, None)."""
    raw = raw_casm_data or b''
    if raw[:4] != b'CASM' or len(raw) < 8:
        return None, None
    fim = 8 + int.from_bytes(raw[4:8], 'big')
    return O.achar_secao_ots(raw[fim:]), fim


def secao_do_arquivo(caminho):
    """Seção OTSc de um arquivo de estilo no disco (sem abrir como aba), ou None se não tem OTS."""
    with open(caminho, 'rb') as f:
        b = f.read()
    i = b.find(b'CASM')
    if i < 0:
        return None
    return secao_do_dados(b[i:])[0]


def trilha_padrao():
    """Um OTS novo (Right 1 ligada com piano, as outras partes desligadas)."""
    import MHS_OtsPadrao
    t = O.Trilha(MHS_OtsPadrao.modelo())
    t.restaurar_padrao()
    return O.Trilha(t.para_bytes())


def completar_ate(secao, quantidade):
    """Acrescenta OTS padrão até a seção ter 'quantidade' trilhas."""
    while len(secao.trilhas) < quantidade:
        t = trilha_padrao()
        t.alterada = True
        secao.trilhas.append(t)


def _copia(e):
    return O.Evento(e.delta, e.tipo, e.dados, e.tipo_meta)


def mesclar_partes(destino, origem_bytes, partes):
    """Trilha igual à de destino, mas com as partes 'partes' (0 a 3) vindas da origem. Com as 4 partes é a trilha de origem inteira."""
    if set(partes) >= {0, 1, 2, 3}:
        t = O.Trilha(origem_bytes)
        t.alterada = True
        return t
    origem = O.Trilha(origem_bytes)
    novos = [_copia(e) for e in destino.eventos]
    for p in sorted(partes):
        da_origem = [_copia(e) for e in origem.eventos if O._parte_do_evento(e) == p]
        runs = O._runs(novos, p)
        if runs:
            for run in reversed(runs[1:]):          # a parte vira um trecho só: o primeiro recebe tudo, os outros somem
                del novos[run[0]:run[-1] + 1]
            r0 = O._runs(novos, p)[0]
            novos[r0[0]:r0[-1] + 1] = da_origem
        else:
            pos = len(novos)
            if novos and novos[-1].tipo == 'meta' and novos[-1].tipo_meta == 0x2F:
                pos -= 1                            # antes do fim de trilha
            novos[pos:pos] = da_origem
    t = O.Trilha(destino.para_bytes())
    t.eventos = novos
    t.alterada = True
    return t


def montar_pares(origens, marcados):
    """Casa os OTS de origem com as posições de destino marcadas. Uma origem só vai para todas as posições; várias origens pedem o mesmo
    número de posições e casam em ordem (a 1ª origem com a 1ª posição, e assim por diante). Devolve [(origem, destino)]; ValueError se
    o número não bate."""
    origens, marcados = sorted(origens), sorted(marcados)
    if not origens or not marcados:
        return []
    if len(origens) == 1:
        return [(origens[0], d) for d in marcados]
    if len(origens) == len(marcados):
        return list(zip(origens, marcados))
    raise ValueError("%d OTS de origem e %d de destino" % (len(origens), len(marcados)))


def aplicar_em_secao(secao, pares, fontes, partes):
    """Escreve na seção os OTS copiados. pares = [(índice da origem, posição de destino)]; fontes = bytes de cada OTS de origem, tirados ANTES
    de qualquer escrita (copiar dentro do mesmo estilo não pode usar um OTS já trocado). Devolve quantos OTS foram escritos."""
    if not pares:
        return 0
    completar_ate(secao, max(d for _, d in pares) + 1)
    for o, d in pares:
        secao.trilhas[d] = mesclar_partes(secao.trilhas[d], fontes[o], partes)
    return len(pares)


def aplicar_em_raw(raw_casm_data, pares, fontes, partes):
    """Mesma coisa num 'raw_casm_data' de uma aba que não está na tela. Devolve o novo raw_casm_data, ou None se o estilo não tem CASM.
    Sem OTSc no estilo, cria os 4 OTS padrão antes de colar."""
    secao, fim = secao_do_dados(raw_casm_data)
    if fim is None:
        return None
    if secao is None:
        secao = O.secao_padrao()
    aplicar_em_secao(secao, pares, fontes, partes)
    raw = raw_casm_data
    return raw[:fim] + O.trocar_secao(raw[fim:], secao.para_bytes())


def trocar_de_lugar(secao, a, b):
    """Troca dois OTS de lugar na seção (os dois são regravados)."""
    secao.trilhas[a], secao.trilhas[b] = secao.trilhas[b], secao.trilhas[a]
    secao.trilhas[a].alterada = True
    secao.trilhas[b].alterada = True


def snapshot_de_estado(estado, nome):
    """Instantâneo de desfazer para uma aba que não está na tela, no mesmo formato de StyleCreatorFrame._snapshot_state."""
    midi = estado.get('current_midi_data')
    return {
        "action": nome,
        "tpb": midi.ticks_per_beat if midi else 480,
        "merged_cache": [m.copy() for m in (estado.get('merged_track_cache') or [])],
        "canais": copy.deepcopy(estado.get('canais')),
        "beats": estado.get('beats_per_measure', 4),
        "tempo": estado.get('current_tempo'),
        "dsp_variation": copy.deepcopy(estado.get('dsp_variation')),
        "dsp_global": copy.deepcopy(estado.get('dsp_global')),
        "audio_style": {n: dict(a) for n, a in (estado.get('audio_style') or {}).items()},
        "audio_volume": estado.get('audio_volume'),
        "audio_pan": estado.get('audio_pan'),
        "raw_casm_data": estado.get('raw_casm_data') or b'',
    }


def aplicar_na_aba(frame, idx, pares, fontes, partes):
    """Cola os OTS numa aba que não está na tela (mexe direto no instantâneo guardado dela, como o Exportar CASM). Devolve True se colou."""
    aba = frame.abas[idx]
    estado = aba.get('estado')
    if not estado:
        return False
    novo = aplicar_em_raw(estado.get('raw_casm_data'), pares, fontes, partes)
    if novo is None:
        return False
    pilha = estado.setdefault('undo_stack', [])
    if len(pilha) >= 30:
        pilha.pop(0)
    pilha.append(snapshot_de_estado(estado, "Copiar OTS"))
    estado['redo_stack'] = []
    estado['raw_casm_data'] = novo
    estado['dirty'] = True
    aba['titulo'] = frame.titulo_da_aba(estado)
    return True


def abas_com_ots(frame):
    """[(índice, título)] das outras abas abertas em que dá para colar OTS (têm estado guardado e CASM)."""
    out = []
    for i, aba in enumerate(getattr(frame, 'abas', []) or []):
        if i == getattr(frame, 'aba_atual', -1):
            continue
        estado = aba.get('estado')
        raw = (estado or {}).get('raw_casm_data') or b''
        if estado and raw[:4] == b'CASM':
            out.append((i, aba.get('titulo') or "Estilo sem nome"))
    return out


def lista_em_texto(numeros):
    """[0, 2] -> 'OTS 1 e 3'"""
    n = [x + 1 for x in numeros]
    if len(n) == 1:
        return "OTS %d" % n[0]
    return "OTS " + ", ".join(str(x) for x in n[:-1]) + " e " + str(n[-1])


# ------------------------------------------------------------------------------------------------------ janela
import wx
from MHS_Utils import falar


def _nome_ots(i):
    return "OTS %d (Main %s)" % (i + 1, "ABCD"[i]) if i < 4 else "OTS %d" % (i + 1)


class GerenciadorOtsDialog(wx.Dialog):
    """Marque os OTS de origem, as partes e onde colar (este estilo e cada aba aberta); Copiar faz tudo de uma vez."""

    def __init__(self, ots_dialog, frame):
        super().__init__(ots_dialog, title="Gerenciador de OTS", size=(560, 720), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.ots_dialog = ots_dialog
        self.frame = frame
        self.secao = ots_dialog.secao
        self.fonte = None                      # None = os OTS deste estilo; senão, a Secao de um arquivo escolhido
        self.fonte_nome = ""
        self.grupos_destino = []               # [(chave, título, CheckListBox)]; chave 'atual' ou o índice da aba

        raiz = wx.BoxSizer(wx.VERTICAL)
        self.rolagem = wx.ScrolledWindow(self, style=wx.VSCROLL)
        self.rolagem.SetScrollRate(0, 20)
        self.corpo = wx.BoxSizer(wx.VERTICAL)
        self.rolagem.SetSizer(self.corpo)

        self.rotulo_origem = wx.StaticText(self.rolagem, label="")
        self.corpo.Add(self.rotulo_origem, 0, wx.LEFT | wx.TOP, 10)
        self.clb_origem = wx.CheckListBox(self.rolagem, choices=[], size=(-1, 100))
        self.clb_origem.SetName("OTS de origem")
        self.clb_origem.Bind(wx.EVT_SET_FOCUS, self._foco("OTS de origem"))
        self.corpo.Add(self.clb_origem, 0, wx.EXPAND | wx.ALL, 8)

        self.corpo.Add(wx.StaticText(self.rolagem, label="Partes a copiar (com as quatro marcadas o OTS vai inteiro):"), 0, wx.LEFT | wx.TOP, 10)
        self.clb_partes = wx.CheckListBox(self.rolagem, choices=list(O.PARTES), size=(-1, 100))
        self.clb_partes.SetName("Partes a copiar")
        self.clb_partes.SetCheckedItems(range(4))
        self.clb_partes.Bind(wx.EVT_SET_FOCUS, self._foco("Partes a copiar"))
        self.corpo.Add(self.clb_partes, 0, wx.EXPAND | wx.ALL, 8)

        self.corpo.Add(wx.StaticText(self.rolagem, label="Onde colar (marque a posição de cada OTS que vai receber):"), 0, wx.LEFT | wx.TOP, 10)
        self._criar_grupo('atual', "Este estilo", max(QTD_PADRAO, len(self.secao.trilhas)))
        for i, titulo in abas_com_ots(frame):
            self._criar_grupo(i, titulo, QTD_PADRAO)
        if not self.grupos_destino[1:]:
            self.corpo.Add(wx.StaticText(self.rolagem, label="(Nenhuma outra aba aberta com estilo. Abra mais estilos para colar neles.)"), 0, wx.LEFT | wx.TOP, 10)

        raiz.Add(self.rolagem, 1, wx.EXPAND)
        botoes = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_copiar = wx.Button(self, wx.ID_OK, "&Copiar")
        self.btn_arquivo = wx.Button(self, wx.ID_ANY, "Origem: outro estilo em &arquivo...")
        self.btn_trocar = wx.Button(self, wx.ID_ANY, "&Trocar dois OTS de lugar...")
        self.btn_cancelar = wx.Button(self, wx.ID_CANCEL, "Cancelar")
        for b in (self.btn_copiar, self.btn_arquivo, self.btn_trocar, self.btn_cancelar):
            botoes.Add(b, 0, wx.ALL, 6)
        raiz.Add(botoes, 0, wx.ALIGN_CENTER)
        self.SetSizer(raiz)

        self.btn_copiar.SetDefault()            # Enter, de dentro de qualquer lista, aperta o Copiar
        self.btn_copiar.Bind(wx.EVT_BUTTON, self.ao_copiar)
        self.btn_arquivo.Bind(wx.EVT_BUTTON, self.ao_escolher_arquivo)
        self.btn_trocar.Bind(wx.EVT_BUTTON, self.ao_trocar)
        self.Bind(wx.EVT_CHAR_HOOK, self._tecla)
        self._preencher_origem(marcar=[ots_dialog.ots])
        self.clb_origem.SetFocus()
        falar("Gerenciador de OTS. " + self.rotulo_origem.GetLabel() + " Espaço marca, Tab passa de uma lista para a outra, Enter copia, Esc cancela.", imediato=True)

    # ---- montagem
    def _foco(self, titulo):
        def tratador(evt):
            falar("Grupo: " + titulo, imediato=True)
            evt.Skip()
        return tratador

    def _criar_grupo(self, chave, titulo, quantidade):
        self.corpo.Add(wx.StaticText(self.rolagem, label=titulo), 0, wx.LEFT | wx.TOP, 10)
        clb = wx.CheckListBox(self.rolagem, choices=[_nome_ots(i) for i in range(quantidade)], size=(-1, 100))
        clb.SetName("Destino: " + titulo)
        clb.Bind(wx.EVT_SET_FOCUS, self._foco("Destino: " + titulo))
        self.corpo.Add(clb, 0, wx.EXPAND | wx.ALL, 8)
        self.grupos_destino.append((chave, titulo, clb))

    def _trilhas_da_fonte(self):
        return (self.fonte or self.secao).trilhas

    def _preencher_origem(self, marcar=()):
        trilhas = self._trilhas_da_fonte()
        self.clb_origem.Set([_nome_ots(i) for i in range(len(trilhas))])
        self.clb_origem.SetCheckedItems([i for i in marcar if i < len(trilhas)])
        if self.fonte is None:
            self.rotulo_origem.SetLabel("OTS de origem (deste estilo):")
        else:
            self.rotulo_origem.SetLabel("OTS de origem (do arquivo %s):" % self.fonte_nome)

    def _tecla(self, evt):
        if evt.GetKeyCode() == wx.WXK_ESCAPE:
            self.EndModal(wx.ID_CANCEL)
            return
        evt.Skip()

    # ---- plano
    def montar_plano(self):
        """Lê as marcas da janela. Devolve (origens, partes, destinos) com destinos = [(chave, título, pares)]; ValueError com a mensagem
        para o usuário se faltar marcar alguma coisa ou o número de origens e destinos não bater."""
        origens = sorted(self.clb_origem.GetCheckedItems())
        if not origens:
            raise ValueError("Marque pelo menos um OTS de origem.")
        partes = sorted(self.clb_partes.GetCheckedItems())
        if not partes:
            raise ValueError("Marque pelo menos uma parte para copiar.")
        destinos = []
        marcou_algo = False
        for chave, titulo, clb in self.grupos_destino:
            marcados = sorted(clb.GetCheckedItems())
            if not marcados:
                continue
            marcou_algo = True
            try:
                pares = montar_pares(origens, marcados)
            except ValueError as erro:
                raise ValueError("Em %s: %s. Marque o mesmo número de OTS dos dois lados, ou só um OTS na origem para colar em vários." % (titulo, erro))
            if chave == 'atual' and self.fonte is None:
                pares = [(o, d) for o, d in pares if o != d]          # colar um OTS nele mesmo não muda nada
            if pares:
                destinos.append((chave, titulo, pares))
        if not marcou_algo:
            raise ValueError("Marque onde colar: pelo menos uma posição em Este estilo ou em outra aba.")
        if not destinos:
            raise ValueError("Nada a copiar: os OTS marcados já são os próprios destinos.")
        return origens, partes, destinos

    def executar(self, origens, partes, destinos):
        """Faz a cópia do plano. Devolve o texto falado com o resultado."""
        fontes = [t.para_bytes() for t in self._trilhas_da_fonte()]       # tirados antes de qualquer escrita
        resumo = []
        for chave, titulo, pares in destinos:
            if chave == 'atual':
                aplicar_em_secao(self.secao, pares, fontes, partes)
                resumo.append("em este estilo (%s)" % ", ".join("%d para %d" % (o + 1, d + 1) for o, d in pares))
            else:
                if aplicar_na_aba(self.frame, chave, pares, fontes, partes):
                    resumo.append("em %s (%s)" % (titulo, ", ".join("%d para %d" % (o + 1, d + 1) for o, d in pares)))
                else:
                    resumo.append("%s não aceita OTS" % titulo)
        so_partes = "" if len(partes) == 4 else " só " + " e ".join(O.PARTES[p] for p in partes) + ","
        return "OTS copiados" + so_partes + " " + "; ".join(resumo) + "."

    # ---- botões
    def ao_copiar(self, evt):
        try:
            origens, partes, destinos = self.montar_plano()
        except ValueError as erro:
            falar(str(erro), imediato=True)
            return
        texto = self.executar(origens, partes, destinos)
        falar(texto, imediato=True)
        self.EndModal(wx.ID_OK)

    def ao_escolher_arquivo(self, evt):
        dlg = wx.FileDialog(self, "Escolha o estilo de onde copiar os OTS", wildcard="Estilos (*.sty;*.prs;*.bcs;*.fps;*.cte)|*.sty;*.prs;*.bcs;*.fps;*.cte|Todos os arquivos|*.*",
                            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST)
        if dlg.ShowModal() != wx.ID_OK:
            dlg.Destroy()
            return
        caminho = dlg.GetPath()
        dlg.Destroy()
        self.usar_arquivo(caminho)

    def usar_arquivo(self, caminho):
        import os
        try:
            secao = secao_do_arquivo(caminho)
        except Exception as erro:
            falar("Não consegui ler o arquivo: %s" % erro, imediato=True)
            return False
        if secao is None or not secao.trilhas:
            falar("Este arquivo não tem One Touch Settings.", imediato=True)
            return False
        self.fonte = secao
        self.fonte_nome = os.path.basename(caminho)
        self._preencher_origem(marcar=[0])
        self.clb_origem.SetFocus()
        falar("Origem trocada para o arquivo %s, com %d OTS. Marque os OTS que quer copiar." % (self.fonte_nome, len(secao.trilhas)), imediato=True)
        return True

    def ao_trocar(self, evt):
        n = len(self.secao.trilhas)
        if n < 2:
            falar("Este estilo tem só um OTS: não há com quem trocar.", imediato=True)
            return
        dlg = wx.Dialog(self, title="Trocar dois OTS de lugar", size=(380, 220))
        v = wx.BoxSizer(wx.VERTICAL)
        v.Add(wx.StaticText(dlg, label="Trocar o:"), 0, wx.ALL, 8)
        c1 = wx.Choice(dlg, choices=[_nome_ots(i) for i in range(n)])
        c1.SetSelection(0)
        v.Add(c1, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        v.Add(wx.StaticText(dlg, label="com o:"), 0, wx.ALL, 8)
        c2 = wx.Choice(dlg, choices=[_nome_ots(i) for i in range(n)])
        c2.SetSelection(1)
        v.Add(c2, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        v.Add(dlg.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALIGN_CENTER | wx.ALL, 8)
        dlg.SetSizer(v)
        c1.SetFocus()
        if dlg.ShowModal() == wx.ID_OK:
            a, b = c1.GetSelection(), c2.GetSelection()
            dlg.Destroy()
            if a == b:
                falar("Escolha dois OTS diferentes.", imediato=True)
                return
            self.trocar(a, b)
            self.EndModal(wx.ID_OK)
            return
        dlg.Destroy()

    def trocar(self, a, b):
        trocar_de_lugar(self.secao, a, b)
        falar("%s e %s trocados de lugar." % (_nome_ots(a), _nome_ots(b)), imediato=True)
