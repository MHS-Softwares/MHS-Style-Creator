"""Velocity mínimo e máximo nas notas JÁ GRAVADAS de uma seção do estilo (tecla V).

Mesma ideia do MHS MIDI Sequencer (tecla V lá também), adaptada ao Style Creator: vale para a SEÇÃO que está
selecionada (Intro A, Main B, Ending...), nos canais selecionados e, se houver Entrada (I) e Saída (O) marcadas
dentro da seção, só no trecho marcado. A parte de conta é pura (sem wx) para poder ser testada sem janela.

Dois modos (o Michel escolhe na janela):
* PROPORCIONAL (padrão): a nota mais fraca do trecho passa a valer o Velocity Mínimo, a mais forte passa a valer o
  Velocity Máximo e as do meio se ajustam proporcionalmente entre as duas.
* SÓ LIMITAR: o que passa do Máximo desce para o Máximo e o que está abaixo do Mínimo sobe para o Mínimo; o que já
  está dentro da faixa não muda.

Só muda o Velocity do note on (o note off, o tempo e os controles ficam como estão).
"""

import math
import threading

import mido
import wx

from MHS_Utils import falar, rotulo_canal

MODO_PROPORCIONAL = 0
MODO_LIMITAR = 1

NOMES_DOS_MODOS = [
    "Proporcional (o mais fraco vira o mínimo, o mais forte vira o máximo)",
    "Só limitar (corta acima do máximo e levanta abaixo do mínimo)",
]


def eh_nota_on(msg):
    return msg.type == 'note_on' and msg.velocity > 0


def _limitar(valor, minimo, maximo):
    return max(minimo, min(maximo, valor))


def faixa_de_velocity(msgs, canais, tick_ini, tick_fim):
    """(menor, maior, quantidade) dos Velocity dos note on dos canais em [tick_ini, tick_fim).
    msgs = lista de mensagens com tempo em delta (o merged_track_cache). Sem nenhuma nota: (None, None, 0)."""
    menor = maior = None
    quantidade = 0
    t = 0
    for msg in msgs:
        t += msg.time
        if getattr(msg, 'channel', None) in canais and eh_nota_on(msg) and tick_ini <= t < tick_fim:
            v = msg.velocity
            quantidade += 1
            if menor is None or v < menor:
                menor = v
            if maior is None or v > maior:
                maior = v
    return menor, maior, quantidade


def nova_velocity(v, atual_min, atual_max, vel_min, vel_max, modo=MODO_PROPORCIONAL):
    """Velocity novo de uma nota que valia v. atual_min/atual_max = menor e maior Velocity do trecho."""
    if vel_min > vel_max:
        vel_min, vel_max = vel_max, vel_min
    if modo == MODO_PROPORCIONAL and atual_max is not None and atual_max > atual_min:
        x = vel_min + (v - atual_min) * (vel_max - vel_min) / float(atual_max - atual_min)
        novo = int(math.floor(x + 0.5))
    else:
        # Só limitar, ou todas as notas com o mesmo Velocity (não há proporção a fazer).
        novo = v
    return _limitar(_limitar(novo, vel_min, vel_max), 1, 127)


def aplicar_velocity(msgs, canais, tick_ini, tick_fim, vel_min, vel_max, modo=MODO_PROPORCIONAL):
    """Devolve (novas_msgs, quantidade, (menor_novo, maior_novo)). Cópias: a lista de entrada não é mexida e o
    tempo (delta) de cada mensagem continua o mesmo."""
    atual_min, atual_max, _ = faixa_de_velocity(msgs, canais, tick_ini, tick_fim)
    novas = []
    quantidade = 0
    menor_novo = maior_novo = None
    t = 0
    for msg in msgs:
        t += msg.time
        if (atual_min is not None and getattr(msg, 'channel', None) in canais
                and eh_nota_on(msg) and tick_ini <= t < tick_fim):
            v = nova_velocity(msg.velocity, atual_min, atual_max, vel_min, vel_max, modo)
            novas.append(msg.copy(velocity=v))
            quantidade += 1
            if menor_novo is None or v < menor_novo:
                menor_novo = v
            if maior_novo is None or v > maior_novo:
                maior_novo = v
        else:
            novas.append(msg.copy())
    return novas, quantidade, (menor_novo, maior_novo)


def texto_dos_canais(canais):
    nomes = [rotulo_canal(c) for c in sorted(canais)]
    if len(nomes) == 1:
        return "Canal " + nomes[0]
    return "Canais " + ", ".join(nomes)


class VelocityTrechoDialog(wx.Dialog):
    """Velocity mínimo e máximo das notas da seção (tecla V). Os dois sliders são iguais aos do Velocity Midi Control
    (Ctrl+Shift+V): falam "Mínimo 55" / "Máximo 100" e tocam uma nota de teste. A seção toca em loop pelo Espaço, com o
    Velocity novo ao vivo, igual à tela de Humanizar; Enter aplica; Esc cancela e devolve a seção como estava."""

    def __init__(self, parent, canais, tick_ini, tick_fim, nome_alvo, usa_io):
        super().__init__(parent, title="Velocity das Notas Gravadas (Mínimo e Máximo)", size=(520, 440))
        self.parent = parent
        self.canais = set(canais)
        self.tick_ini = tick_ini
        self.tick_fim = tick_fim
        self.original_cache = [m.copy() for m in parent.merged_track_cache]
        self.atual_min, self.atual_max, self.quantidade = faixa_de_velocity(
            self.original_cache, self.canais, tick_ini, tick_fim)
        self.aplicadas = 0
        self.faixa_nova = (None, None)
        self.timer_nota = None

        onde = f"{nome_alvo}, no trecho marcado com I e O" if usa_io else nome_alvo
        self.resumo = (f"{onde}. {texto_dos_canais(self.canais)}: {self.quantidade} notas, "
                       f"Velocity de {self.atual_min} a {self.atual_max}.")

        vbox = wx.BoxSizer(wx.VERTICAL)
        self.lbl_resumo = wx.StaticText(self, label=self.resumo)
        vbox.Add(self.lbl_resumo, 0, wx.ALL, 10)

        vbox.Add(wx.StaticText(self, label="Velocity Mínimo (1 - 127):"), 0, wx.LEFT | wx.RIGHT, 10)
        self.sl_min = wx.Slider(self, value=self.atual_min, minValue=1, maxValue=127, style=wx.SL_HORIZONTAL | wx.SL_LABELS)
        self.sl_min.SetPageSize(1)
        self.sl_min.SetLineSize(1)
        self.sl_min.SetName("Velocity Mínimo")
        vbox.Add(self.sl_min, 0, wx.EXPAND | wx.ALL, 10)

        vbox.Add(wx.StaticText(self, label="Velocity Máximo (1 - 127):"), 0, wx.LEFT | wx.RIGHT, 10)
        self.sl_max = wx.Slider(self, value=self.atual_max, minValue=1, maxValue=127, style=wx.SL_HORIZONTAL | wx.SL_LABELS)
        self.sl_max.SetPageSize(1)
        self.sl_max.SetLineSize(1)
        self.sl_max.SetName("Velocity Máximo")
        vbox.Add(self.sl_max, 0, wx.EXPAND | wx.ALL, 10)

        vbox.Add(wx.StaticText(self, label="Modo:"), 0, wx.LEFT | wx.RIGHT, 10)
        self.ch_modo = wx.Choice(self, choices=NOMES_DOS_MODOS, name="Modo")
        self.ch_modo.SetSelection(MODO_PROPORCIONAL)
        vbox.Add(self.ch_modo, 0, wx.EXPAND | wx.ALL, 10)

        vbox.Add(wx.StaticText(self, label="Espaço toca e para a seção com o Velocity novo. Enter aplica. Esc cancela."),
                 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        vbox.Add(self.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALIGN_RIGHT | wx.ALL, 10)
        self.SetSizer(vbox)

        self.sl_min.Bind(wx.EVT_SLIDER, self.on_slider_min)
        self.sl_max.Bind(wx.EVT_SLIDER, self.on_slider_max)
        self.ch_modo.Bind(wx.EVT_CHOICE, self.on_modo)
        self.Bind(wx.EVT_BUTTON, self.on_cancelar, id=wx.ID_CANCEL)
        self.Bind(wx.EVT_BUTTON, self.on_ok, id=wx.ID_OK)
        self.Bind(wx.EVT_CLOSE, self.on_cancelar)
        self.Bind(wx.EVT_CHAR_HOOK, self.on_key)
        self.Bind(wx.EVT_INIT_DIALOG, self.on_init_dialog)
        self.timer_debounce = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, lambda e: self.executar_preview(), self.timer_debounce)

    def on_init_dialog(self, event):
        event.Skip()
        # Foco no Velocity Mínimo (o primeiro campo); o resumo é falado em seguida.
        self.sl_min.SetFocus()
        wx.CallLater(500, lambda: self and falar(self.resumo, imediato=True))

    def valores(self):
        return self.sl_min.GetValue(), self.sl_max.GetValue(), self.ch_modo.GetSelection()

    def calcular(self):
        """Refaz a conta a partir da seção ORIGINAL com o que está nos sliders agora."""
        vmin, vmax, modo = self.valores()
        novas, self.aplicadas, self.faixa_nova = aplicar_velocity(
            self.original_cache, self.canais, self.tick_ini, self.tick_fim, vmin, vmax, modo)
        return novas

    def executar_preview(self):
        """Põe o Velocity novo na seção ao vivo (e recarrega o loop se estiver tocando), igual ao Humanizar."""
        self.parent.merged_track_cache = self.calcular()
        self.parent.prepare_section_cache()
        if getattr(self.parent, 'playing', False):
            self.parent.anchor_tick = self.parent.current_accumulated_ticks
            self.parent.force_reload_loop = True

    def restaurar_original(self):
        self.parent.merged_track_cache = [m.copy() for m in self.original_cache]
        self.parent.prepare_section_cache()
        if getattr(self.parent, 'playing', False):
            self.parent.anchor_tick = self.parent.current_accumulated_ticks
            self.parent.force_reload_loop = True

    def tocar_nota_preview(self, vel):
        """Toca um C4 com esse Velocity (igual ao Velocity Midi Control) para ouvir o timbre sem o teclado físico."""
        saida = getattr(self.parent, 'midi_out', None)
        if not saida:
            return
        atual = getattr(self.parent, 'canal_atual', None)
        ch = atual if atual in self.canais else min(self.canais)
        nota = 60
        try: saida.send(mido.Message('note_off', channel=ch, note=nota, velocity=0))
        except Exception: pass
        try: saida.send(mido.Message('note_on', channel=ch, note=nota, velocity=vel))
        except Exception: pass
        if self.timer_nota:
            self.timer_nota.cancel()

        def _soltar():
            s = getattr(self.parent, 'midi_out', None)
            if s:
                try: s.send(mido.Message('note_off', channel=ch, note=nota, velocity=0))
                except Exception: pass
        self.timer_nota = threading.Timer(0.3, _soltar)
        self.timer_nota.start()

    def on_slider_min(self, event):
        val = self.sl_min.GetValue()
        if val > self.sl_max.GetValue():
            self.sl_max.SetValue(val)
        self.timer_debounce.Start(100, oneShot=True)
        self.tocar_nota_preview(val)
        falar(f"Mínimo {val}", imediato=True)
        event.Skip()

    def on_slider_max(self, event):
        val = self.sl_max.GetValue()
        if val < self.sl_min.GetValue():
            self.sl_min.SetValue(val)
        self.timer_debounce.Start(100, oneShot=True)
        self.tocar_nota_preview(val)
        falar(f"Máximo {val}", imediato=True)
        event.Skip()

    def on_modo(self, event):
        self.timer_debounce.Start(100, oneShot=True)
        event.Skip()

    def _fim_da_nota_de_teste(self):
        if self.timer_nota:
            self.timer_nota.cancel()
            self.timer_nota = None

    def on_ok(self, event=None):
        self.timer_debounce.Stop()
        self._fim_da_nota_de_teste()
        self.EndModal(wx.ID_OK)

    def on_cancelar(self, event=None):
        # Cancelar (botão, Esc ou X) cancela de verdade: desfaz o preview ao vivo.
        self.timer_debounce.Stop()
        self._fim_da_nota_de_teste()
        self.restaurar_original()
        self.EndModal(wx.ID_CANCEL)

    def on_key(self, event):
        code = event.GetKeyCode()
        foco = wx.Window.FindFocus()
        no_cancelar = isinstance(foco, wx.Button) and foco.GetId() == wx.ID_CANCEL
        if code in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
            if no_cancelar:
                self.on_cancelar()
            else:
                self.on_ok()
            return
        if code == wx.WXK_ESCAPE:
            self.on_cancelar()
            return
        if code == wx.WXK_SPACE and not isinstance(foco, wx.Button):
            # Espaço = tocar/parar a seção, Ctrl+Espaço = tocar/pausar (o mesmo esquema do Humanizar e do Drum Setup).
            if event.ControlDown() and not event.AltDown() and not event.ShiftDown():
                self.parent.OnTogglePause(None)
                return
            if not event.ControlDown() and not event.AltDown() and not event.ShiftDown():
                self.executar_preview()
                self.parent.OnTogglePlay(None)
                return
        event.Skip()
