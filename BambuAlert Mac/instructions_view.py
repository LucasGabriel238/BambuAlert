import tkinter as tk
from tkinter import ttk

from localization import DEFAULT_LANGUAGE, translate


def create_instructions(parent, language: str = DEFAULT_LANGUAGE) -> tuple[ttk.Frame, tk.Text]:
    page = ttk.Frame(parent, style="Panel.TFrame", padding=(20, 16))
    page.columnconfigure(0, weight=1)
    page.rowconfigure(0, weight=1)

    guide = tk.Text(
        page, width=1, height=1, wrap="word", font=("Helvetica Neue", 10),
        borderwidth=0, highlightthickness=0, spacing3=7, exportselection=False,
    )
    guide.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
    scroll = ttk.Scrollbar(page, orient="vertical", command=guide.yview)
    scroll.grid(row=0, column=1, sticky="ns")
    guide.configure(yscrollcommand=scroll.set)
    guide.tag_configure("title", font=("Helvetica Neue", 16, "bold"), spacing3=9)
    guide.tag_configure("section", font=("Helvetica Neue", 12, "bold"), spacing1=8, spacing3=5)
    guide.tag_configure("label", font=("Helvetica Neue", 10, "bold"))
    render_instructions(guide, language)
    return page, guide


def render_instructions(guide: tk.Text, language: str):
    def line(text, tag=None):
        guide.insert("end", translate(text, language) + "\n", (tag,) if tag else ())

    start = guide.index("@0,0")
    guide.configure(state="normal")
    guide.delete("1.0", "end")
    line("Conectar uma Bambu Lab A1", "title")
    line("Ligue a impressora e conecte o computador à mesma rede local.")
    line("Onde encontrar os dados na A1", "section")
    for label, step in (
        ("Nome", "Escolha um nome para identificar a impressora, como A1 da bancada."),
        ("IP local", "Abra Configurações → Rede ou WLAN e procure Endereço IP. "
                     "Em alguns firmwares, o IP aparece em Somente LAN."),
        ("Número de série", "Abra Configurações → Dispositivo e copie o número de série da impressora."),
        ("Código de acesso LAN", "Em Configurações, abra Somente LAN (LAN Only Mode), geralmente na terceira página. "
                                 "Procure Código de acesso (Access Code), de oito caracteres. "
                                 "Em alguns firmwares, ele aparece em Rede ou WLAN."),
    ):
        guide.insert("end", translate(label, language) + "  ", "label")
        line(step)
    line(
        "Para continuar enviando impressões pelo Bambu Handy, mantenha Somente LAN desligado. "
        "Se o código não aparecer, tente importar pelo Bambu Studio.",
    )

    line("Importar do Bambu Studio", "section")
    line(
        "Na aba Impressoras, clique em Importar do Bambu Studio e selecione uma A1. "
        "Marque Incluir códigos LAN salvos quando disponível. Clique em Preencher cadastro para revisar os dados "
        "ou em Salvar selecionadas para cadastrar as A1 de uma vez.",
    )

    line("Salvar e testar", "section")
    line(
        "Para preencher à mão, comece em Impressoras → Nova impressora. "
        "Com os dados preenchidos, clique em Salvar cadastro e depois em Testar conexão.",
    )
    guide.configure(state="disabled")
    guide.yview(start)
