import sqlite3
import tkinter as tk
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime
from queue import Empty, SimpleQueue
from threading import Thread
from tkinter import messagebox, ttk

from appearance import (
    DARK, LIGHT, AppearancePreferences, apply_combobox_list_style, apply_text_style, apply_widget_styles,
)
from bambu import (
    ACTIVE_PRINT_STATES, STALE_TELEMETRY, ConnectionTestError, PrinterSnapshot, is_printer_reachable, numeric_value, test_connection,
)
from dashboard_view import DashboardView
from desktop_alerts import DesktopAlerts
from error_catalog import describe_error, error_word, hms_codes, load_error_messages
from instructions_view import create_instructions, render_instructions
from localization import DEFAULT_LANGUAGE, LANGUAGES, LanguagePreferences, Localizer, Phrase, phrase, translate
from monitoring import PrinterMonitor, Report
from notification_size import MAX_NOTICE_SIZE, MIN_NOTICE_SIZE, NotificationSizePreferences
from notification_sounds import MAX_VOLUME, SOUND_LABELS, NotificationSoundPreferences
from percentage_control import PercentageControl
from printer_status import (
    JOB_STATES, MONITOR_CONNECTING, MONITOR_NEEDS_CODE, PRINT_STATES, remaining_text, temperature_text,
)
from printers import Printer, PrinterStore
from studio import StudioImportError, StudioPrinter, discover_studio_printers, load_studio_printers
from task_view import TaskView
from tasks import TaskStore


def print_details(snapshot: PrinterSnapshot, language: str = DEFAULT_LANGUAGE) -> str:
    def label(message):
        return translate(message, language)

    status = snapshot.status
    state = snapshot.print_state
    percent = snapshot.progress
    error = error_word(status.get("print_error"))
    hms = status.get("hms")
    codes = hms_codes(hms)
    ams = status.get("ams", {})
    ams_units = ams.get("ams")
    active_slot = numeric_value(ams.get("tray_now"))

    print_state = label(PRINT_STATES.get(state, state or "Sem dados"))
    if percent is not None and state in ACTIVE_PRINT_STATES:
        print_state = f"{print_state} · {percent}%"

    ams_state = label("Sem dados")
    if isinstance(ams_units, list):
        ams_state = label(phrase("{count} unidade(s) detectada(s)", count=len(ams_units))
                          if ams_units else "Nenhuma unidade detectada")
    if active_slot == 254:
        ams_state += " · " + label("rolo externo em uso")
    elif active_slot is not None and 0 <= active_slot < 16:
        unit, slot = divmod(active_slot, 4)
        ams_state += " · " + label(phrase("AMS {unit}, entrada {slot} em uso", unit=unit + 1, slot=slot + 1))

    messages = load_error_messages(language) if error or codes else {}
    lines = [
        f"{label('Impressão')}   {print_state}",
        f"{label('Temperatura do bico')}   {temperature_text(snapshot.nozzle_temperature, language)}",
        f"{label('Temperatura da mesa')}   {temperature_text(snapshot.bed_temperature, language)}",
    ]
    if state in JOB_STATES and snapshot.job_name:
        lines.append(f"{label('Arquivo')}   {snapshot.job_name}")
    if state in ACTIVE_PRINT_STATES and snapshot.remaining_minutes is not None:
        lines.append(f"{label('Tempo restante')}   {remaining_text(snapshot.remaining_minutes, language)}")
    error_label = label("Erro de impressão")
    if error:
        lines.extend(("", error_label, describe_error(f"{error:08X}", messages, language)))
    else:
        lines.append(f"{error_label}   " + label("Sem dados" if error is None else "Nenhum"))
    hms_label = label("Diagnóstico HMS")
    if codes:
        lines.extend(("", hms_label))
        lines.extend(f"• {describe_error(code, messages, language)}" for code in codes)
    else:
        if hms:
            hms_text = "Aviso recebido sem um código legível."
        else:
            hms_text = "Nenhuma ocorrência" if isinstance(hms, list) else "Sem dados"
        lines.append(f"{hms_label}   {label(hms_text)}")
    if error or codes:
        lines.append("")
    lines.extend((f"AMS   {ams_state}", f"{label('Firmware')}   {snapshot.firmware or label('Sem dados')}"))
    return "\n".join(lines)


MAX_PENDING_REPORTS = 256
MAX_REPORTS_PER_POLL = 12
MAX_PENDING_POPUPS = 40


class PrinterApp:
    def __init__(self, root: tk.Tk, store: PrinterStore):
        self.root = root
        self.store = store
        self.printers: dict[str, Printer] = {}
        self.connection_pool = ThreadPoolExecutor(max_workers=6)
        self.connection_checks: dict[str, Future[bool]] = {}
        self.offline_serials: set[str] = set()
        self.connection_timer: str | None = None
        self.monitor = PrinterMonitor()
        self.monitor_timer: str | None = None
        self.monitor_status: dict[str, tuple[bool, str | Phrase]] = {}
        self.live_snapshots: dict[str, PrinterSnapshot] = {}
        self.print_states: dict[str, str] = {}
        self.alert_reports: deque[tuple[str, Report]] = deque()
        self.last_telemetry: dict[str, float] = {}
        self.monitor_overflow = False
        self.result = SimpleQueue()
        self.busy = False
        self.testing = False
        self.form_serial = ""
        self.fields = {name: tk.StringVar(root) for name in ("name", "address", "serial", "code")}
        self.fields["serial"].trace_add("write", self.on_serial_change)
        self.language_preferences = LanguagePreferences(store.path)
        self.locale = Localizer(self.language_preferences.get())
        self.language_feedback = self.locale.variable(root)
        self.status = self.locale.variable(root, "Nenhum teste executado")
        self.notice = self.locale.variable(root)
        self.monitor_feedback = self.locale.variable(root)
        self.result_details = ""
        self.appearance = AppearancePreferences(store.path)
        self.dark_mode = tk.BooleanVar(root, self.appearance.dark_enabled())
        self.palette = DARK if self.dark_mode.get() else LIGHT
        self.theme_feedback = self.locale.variable(root)
        self.sound_preferences = NotificationSoundPreferences(store.path)
        self.sound_feedback = self.locale.variable(root)
        self.size_preferences = NotificationSizePreferences(store.path)
        widget = self.locale.widget

        root.title("Bambu Alertas")
        width = max(810, min(1280, root.winfo_screenwidth() - 72))
        height = max(550, min(810, root.winfo_screenheight() - 100))
        root.geometry(f"{width}x{height}")
        root.minsize(810, 550)
        self.style = ttk.Style(root)
        self.style.theme_use("clam")

        content = ttk.Frame(root, padding=(28, 15))
        content.pack(fill="both", expand=True)
        ttk.Label(content, text="Bambu Alertas", style="Header.TLabel").pack(anchor="w", pady=(0, 12))
        self.tabs = ttk.Notebook(content, style="Navigation.TNotebook")
        self.tabs.pack(fill="both", expand=True)
        self.tasks = TaskView(self.tabs, TaskStore(store.path), self.locale)
        self.desktop_alerts = DesktopAlerts(
            root, self.alert_shown, self.alert_hidden, sound=self.sound_preferences.get(),
            volume=self.sound_preferences.get_volume(), size=self.size_preferences.get(), locale=self.locale,
        )
        self.tabs.add(self.tasks)
        page = ttk.Frame(self.tabs, padding=(0, 10, 0, 0))
        self.printer_page = page
        self.tabs.add(page)
        self.dashboard = DashboardView(self.tabs, self.locale, self.open_dashboard_printer, self.add_dashboard_printer)
        self.tabs.add(self.dashboard)
        instructions, self.instructions_text = create_instructions(self.tabs, self.locale.language)
        self.tabs.add(instructions)
        accessibility = ttk.Frame(self.tabs, style="Panel.TFrame", padding=(20, 16))
        widget(ttk.Label, accessibility, text="Idioma", style="Section.TLabel").pack(anchor="w")
        self.language_options = self.accessibility_picker(accessibility, self.change_language)
        self.language_options.configure(values=tuple(LANGUAGES.values()))
        self.language_options.current(tuple(LANGUAGES).index(self.locale.language))
        ttk.Label(accessibility, textvariable=self.language_feedback, style="Error.TLabel").pack(anchor="w", pady=(8, 0))
        widget(ttk.Label, accessibility, text="Aparência", style="Section.TLabel").pack(anchor="w", pady=(12, 0))
        self.theme_switch = widget(
            ttk.Checkbutton, accessibility, text="Tema noturno", variable=self.dark_mode, command=self.change_theme,
        )
        self.theme_switch.pack(anchor="w", pady=(12, 0))
        ttk.Label(accessibility, textvariable=self.theme_feedback, style="Error.TLabel").pack(anchor="w", pady=(8, 0))
        widget(ttk.Label, accessibility, text="Som da notificação", style="Section.TLabel").pack(anchor="w", pady=(16, 0))
        self.sound_options = self.accessibility_picker(accessibility, self.change_notification_sound)
        self.render_sound_options()
        notice_controls = ttk.Frame(accessibility, style="Panel.TFrame")
        notice_controls.pack(fill="x", pady=(10, 0))
        self.volume_control = PercentageControl(
            notice_controls, self.locale, label="Volume", bounds=(0, MAX_VOLUME),
            initial=self.desktop_alerts.volume, apply=self.desktop_alerts.set_volume,
            save=self.sound_preferences.save_volume, feedback=self.sound_feedback,
            error="Não foi possível salvar o volume. Tente novamente.",
        )
        self.volume_control.grid(row=0, column=0, sticky="w", padx=(0, 24))
        self.size_control = PercentageControl(
            notice_controls, self.locale, label="Tamanho da notificação",
            bounds=(MIN_NOTICE_SIZE, MAX_NOTICE_SIZE), initial=self.desktop_alerts.size,
            apply=self.desktop_alerts.set_size, save=self.size_preferences.save, feedback=self.sound_feedback,
            error="Não foi possível salvar o tamanho das notificações. Tente novamente.",
        )
        self.size_control.grid(row=0, column=1, sticky="w")
        widget(ttk.Button, accessibility, text="Testar notificação", command=self.desktop_alerts.preview).pack(
            anchor="w", pady=(12, 0),
        )
        ttk.Label(accessibility, textvariable=self.sound_feedback, style="Error.TLabel").pack(anchor="w", pady=(8, 0))
        self.tabs.add(accessibility)
        self.render_tab_titles()
        self.tabs.enable_traversal()
        self.tabs.bind("<<NotebookTabChanged>>", self.on_tab_change)
        page.columnconfigure(1, weight=1)
        page.rowconfigure(0, weight=1)

        saved = ttk.Frame(page, style="Panel.TFrame", padding=14)
        saved.grid(row=0, column=0, sticky="ns", padx=(0, 12))
        widget(ttk.Label, saved, text="Cadastradas", style="Section.TLabel").pack(anchor="w", pady=(0, 10))
        self.list = ttk.Treeview(saved, columns=("name", "address"), show="headings", selectmode="extended",
                                 style="Printers.Treeview")
        self.list.heading("name", text=self.locale.text("Nome"))
        self.list.heading("address", text="IP")
        self.list.column("name", width=138, minwidth=100, stretch=False)
        self.list.column("address", width=112, minwidth=96, stretch=False)
        scroll = ttk.Scrollbar(saved, orient="vertical", command=self.list.yview)
        self.list.configure(yscrollcommand=scroll.set)
        self.new_button = widget(ttk.Button, saved, text="Nova impressora", command=self.clear_form)
        self.new_button.pack(side="bottom", fill="x", pady=(10, 0))
        self.import_button = widget(ttk.Button, saved, text="Importar do Bambu Studio", command=self.import_from_studio)
        self.import_button.pack(side="bottom", fill="x", pady=(10, 0))
        self.forget_button = widget(ttk.Button, saved, text="Esquecer impressora", command=self.forget_selected_printers)
        self.forget_button.pack(side="bottom", fill="x", pady=(10, 0))
        self.select_all_button = widget(ttk.Button, saved, text="Selecionar todas", command=self.select_all_printers)
        self.select_all_button.pack(side="bottom", fill="x", pady=(10, 0))
        scroll.pack(side="right", fill="y")
        self.list.pack(side="left", fill="both", expand=True)
        self.list.bind("<<TreeviewSelect>>", self.select_printer)
        self.list.bind("<Control-a>", self.select_all_printers)
        if root.tk.call("tk", "windowingsystem") == "aqua":
            self.list.bind("<Command-a>", self.select_all_printers)

        form = ttk.Frame(page, style="Panel.TFrame", padding=(18, 13))
        form.grid(row=0, column=1, sticky="nsew")
        form.columnconfigure(1, weight=1)
        form.rowconfigure(10, weight=1)
        ttk.Label(form, text="Bambu Lab A1", style="Section.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 9),
        )
        self.entries = {}
        for row, (name, label) in enumerate((
            ("name", "Nome"), ("address", "IP local"),
            ("serial", "Número de série"), ("code", "Código de acesso LAN"),
        ), start=1):
            widget(ttk.Label, form, text=label).grid(row=row, column=0, sticky="w", padx=(0, 12), pady=3)
            entry = ttk.Entry(form, textvariable=self.fields[name], show="•" if name == "code" else "")
            entry.grid(row=row, column=1, sticky="ew", pady=3)
            self.entries[name] = entry

        actions = ttk.Frame(form, style="Panel.TFrame")
        actions.grid(row=5, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self.save_button = widget(ttk.Button, actions, text="Salvar cadastro", command=self.save_printer)
        self.save_button.pack(side="left", padx=(0, 8))
        self.test_button = widget(ttk.Button, actions, text="Testar conexão", command=self.start_test, style="Action.TButton")
        self.test_button.pack(side="left")
        ttk.Label(form, textvariable=self.notice, wraplength=420).grid(row=6, column=0, columnspan=2, sticky="w")
        ttk.Label(form, textvariable=self.monitor_feedback, wraplength=420).grid(
            row=7, column=0, columnspan=2, sticky="w", pady=(4, 0),
        )

        ttk.Separator(form).grid(row=8, column=0, columnspan=2, sticky="ew", pady=(6, 10))
        self.result_title = ttk.Label(form, textvariable=self.status, style="Section.TLabel", wraplength=440)
        self.result_title.grid(row=9, column=0, columnspan=2, sticky="w")
        details_panel = ttk.Frame(form, style="Panel.TFrame")
        details_panel.grid(row=10, column=0, columnspan=2, sticky="nsew", pady=(5, 0))
        self.details = tk.Text(
            details_panel, height=6, width=1, wrap="word", font=("Helvetica Neue", 10), state="disabled",
            borderwidth=0, highlightthickness=0,
        )
        details_scroll = ttk.Scrollbar(details_panel, orient="vertical", command=self.details.yview)
        details_scroll.pack(side="right", fill="y")
        self.details.configure(yscrollcommand=details_scroll.set)
        self.details.pack(side="left", fill="both", expand=True)
        self.render_theme()
        self.root.bind("<Destroy>", self.close_background_work, add="+")
        self.refresh_list()
        self.check_pending_credentials()
        self.monitor_timer = self.root.after(200, self.poll_monitor)
        self.tabs.focus_set()

    def accessibility_picker(self, parent, on_selection):
        picker = ttk.Combobox(parent, state="readonly", width=27, font=("Helvetica Neue", 10))
        picker.configure(postcommand=lambda: apply_combobox_list_style(picker, self.palette))
        picker.bind("<<ComboboxSelected>>", on_selection)
        picker.pack(anchor="w", pady=(8, 0))
        return picker

    def render_sound_options(self):
        self.sound_options.configure(values=tuple(self.locale.text(label) for label in SOUND_LABELS.values()))
        self.sound_options.current(tuple(SOUND_LABELS).index(self.desktop_alerts.sound))

    def render_tab_titles(self):
        instructions_mnemonic = 2 if self.locale.language in {"pt-BR", "es"} else 0
        titles = ("Tarefas", "Impressoras", "Visão geral", "Instruções", "Acessibilidade")
        for page, title, underline in zip(self.tabs.tabs(), titles, (0, 0, 0, instructions_mnemonic, 0)):
            self.tabs.tab(page, text=self.locale.text(title), underline=underline)

    def change_language(self, _event=None):
        index = self.language_options.current()
        if index < 0:
            return
        language = tuple(LANGUAGES)[index]
        try:
            self.language_preferences.save(language)
        except (ValueError, sqlite3.Error):
            self.language_options.current(tuple(LANGUAGES).index(self.locale.language))
            self.language_feedback.set("Não foi possível salvar o idioma. Tente novamente.")
            return
        self.language_feedback.set("")
        self.locale.change(language)
        self.render_sound_options()
        self.render_tab_titles()
        self.list.heading("name", text=self.locale.text("Nome"))
        for serial, printer in self.printers.items():
            if not printer.address:
                self.list.set(serial, "address", self.locale.text("IP pendente"))
        self.tasks.render_language()
        render_instructions(self.instructions_text, language)
        self.render_result_details()
        self.desktop_alerts.render_language()
        self.refresh_dashboard()

    def render_theme(self):
        apply_widget_styles(self.root, self.style, self.palette)
        apply_text_style(self.instructions_text, self.palette)
        apply_text_style(self.details, self.palette)
        self.list.tag_configure("offline", foreground=self.palette.error)
        self.dashboard.set_palette(self.palette)

    def change_theme(self):
        enabled = self.dark_mode.get()
        try:
            self.appearance.set_dark_enabled(enabled)
        except sqlite3.Error:
            self.dark_mode.set(self.palette is DARK)
            self.theme_feedback.set("Não foi possível salvar o tema. Tente novamente.")
            return
        self.palette = DARK if enabled else LIGHT
        self.render_theme()
        self.theme_feedback.set("")

    def change_notification_sound(self, _event=None):
        index = self.sound_options.current()
        if index < 0:
            return
        sound = tuple(SOUND_LABELS)[index]
        try:
            self.sound_preferences.save(sound)
        except (ValueError, sqlite3.Error):
            self.sound_options.current(tuple(SOUND_LABELS).index(self.desktop_alerts.sound))
            self.sound_feedback.set("Não foi possível salvar o som. Tente novamente.")
            return
        self.desktop_alerts.sound = sound
        self.sound_feedback.set("")

    def on_tab_change(self, _event):
        selected = self.tabs.select()
        if selected == str(self.tasks):
            self.tasks.refresh()
        elif selected == str(self.dashboard):
            self.refresh_dashboard()

    def refresh_dashboard(self):
        self.dashboard.refresh(self.printers, self.live_snapshots, self.monitor_status, self.offline_serials)

    def open_dashboard_printer(self, serial):
        if self.busy or serial not in self.printers:
            return
        self.tabs.select(self.printer_page)
        if self.list.selection() == (serial,):
            self.show_printer_status(serial)
        else:
            self.list.selection_set(serial)
        self.list.see(serial)
        self.list.focus(serial)
        self.list.focus_set()

    def add_dashboard_printer(self):
        if not self.busy:
            self.tabs.select(self.printer_page)
            self.clear_form()

    def refresh_list(self, *, recheck: tuple[str, ...] = ()):
        previous = self.printers
        self.printers = {printer.serial: printer for printer in self.store.list()}
        for serial in previous.keys() - self.printers.keys():
            self.clear_connection_check(serial)
        self.list.delete(*self.list.get_children())
        for serial, printer in self.printers.items():
            old = previous.get(serial)
            if old is None or old.address != printer.address or serial in recheck:
                self.clear_connection_check(serial)
                if printer.address:
                    self.connection_checks[serial] = self.connection_pool.submit(is_printer_reachable, printer.address)
            address = printer.address or self.locale.text("IP pendente")
            self.list.insert("", "end", iid=serial, values=(printer.name, address))
        if self.connection_checks and self.connection_timer is None:
            self.connection_timer = self.root.after(100, self.apply_connection_checks)
        self.sync_monitors()
        self.update_printer_actions()

    def clear_connection_check(self, serial: str):
        self.offline_serials.discard(serial)
        check = self.connection_checks.pop(serial, None)
        if check is not None:
            check.cancel()

    def apply_connection_checks(self):
        self.connection_timer = None
        for serial, check in list(self.connection_checks.items()):
            if not check.done():
                continue
            del self.connection_checks[serial]
            if not check.result():
                self.offline_serials.add(serial)
            self.update_connection_tag(serial)
        if self.connection_checks:
            self.connection_timer = self.root.after(100, self.apply_connection_checks)
        if self.tabs.select() == str(self.dashboard):
            self.refresh_dashboard()

    def update_connection_tag(self, serial: str):
        active, status = self.monitor_status.get(serial, (False, MONITOR_CONNECTING))
        unavailable = not active and (status != MONITOR_CONNECTING or serial in self.offline_serials)
        self.list.item(serial, tags=("offline",) if unavailable else ())

    def close_background_work(self, event):
        if event.widget is not self.root:
            return
        if self.connection_timer is not None:
            self.root.after_cancel(self.connection_timer)
        if self.monitor_timer is not None:
            self.root.after_cancel(self.monitor_timer)
        self.connection_pool.shutdown(wait=False, cancel_futures=True)
        self.monitor.close()
        self.volume_control.flush(show_feedback=False)
        self.size_control.flush(show_feedback=False)
        self.desktop_alerts.close()

    def sync_monitors(self):
        for serial in self.monitor_status.keys() - self.printers.keys():
            self.monitor.pause(serial)
            del self.monitor_status[serial]
            self.live_snapshots.pop(serial, None)
            self.print_states.pop(serial, None)
            self.last_telemetry.pop(serial, None)

        for serial, printer in self.printers.items():
            if not printer.address:
                self.monitor.pause(serial)
                self.live_snapshots.pop(serial, None)
                self.monitor_status[serial] = (False, "Informe o IP local para receber alertas.")
                self.update_connection_tag(serial)
                continue
            try:
                code = self.store.lan_code(serial)
            except (OSError, ValueError, sqlite3.Error):
                code = ""
            if not code:
                self.monitor.pause(serial)
                self.live_snapshots.pop(serial, None)
                self.monitor_status[serial] = (False, MONITOR_NEEDS_CODE)
            elif self.monitor.watch(printer, code):
                self.live_snapshots.pop(serial, None)
                self.monitor_status[serial] = (False, MONITOR_CONNECTING)
            self.update_connection_tag(serial)
        self.show_monitor_status()
        if self.tabs.select() == str(self.dashboard):
            self.refresh_dashboard()

    def show_monitor_status(self):
        selected = self.list.selection()
        status = self.monitor_status.get(selected[0]) if len(selected) == 1 else None
        status_text = status[1] if status else ""
        timestamp = self.last_telemetry.get(selected[0]) if len(selected) == 1 else None
        if timestamp is not None:
            message = status_text if isinstance(status_text, Phrase) else phrase(status_text)
            status_text = phrase(
                "{status} Última leitura às {time}.", status=message,
                time=datetime.fromtimestamp(timestamp).strftime("%H:%M:%S"),
            )
        self.monitor_feedback.set(status_text)
        count = len(self.printers)
        monitoring = sum(active for active, _ in self.monitor_status.values())
        if self.monitor_overflow:
            self.tasks.monitor_summary.set("Monitoramento sobrecarregado. Alguns eventos podem faltar.")
            return
        self.tasks.monitor_summary.set(
            phrase("Monitorando {monitoring} de {count} impressoras", monitoring=monitoring, count=count)
            if count else "Cadastre uma A1 para receber alertas."
        )

    def poll_monitor(self):
        selected = self.list.selection()
        selected_serial = selected[0] if len(selected) == 1 and not self.testing else None
        previous = self.live_snapshots.get(selected_serial) if selected_serial is not None else None
        monitor_changed = False
        budget = MAX_PENDING_REPORTS - len(self.alert_reports)
        for update in self.monitor.drain(budget):
            if update.overflow:
                self.monitor_overflow = True
                continue
            if update.report is not None:
                self.alert_reports.append((update.serial, update.report))
                continue
            monitor_changed = True
            if update.snapshot is None:
                self.live_snapshots.pop(update.serial, None)
                error = phrase(update.error) if isinstance(update.error, str) else update.error
                status = STALE_TELEMETRY if update.error == STALE_TELEMETRY else phrase("Alertas em pausa. {error}", error=error)
                self.monitor_status[update.serial] = (False, status)
            else:
                self.monitor_status[update.serial] = (True, "Recebendo alertas desta impressora.")
                self.live_snapshots[update.serial] = update.snapshot
                if update.snapshot.received_at is not None:
                    self.last_telemetry[update.serial] = update.snapshot.received_at
            self.update_connection_tag(update.serial)
        self.show_monitor_status()
        if monitor_changed and self.tabs.select() == str(self.dashboard):
            self.refresh_dashboard()
        if selected_serial is not None:
            snapshot = self.live_snapshots.get(selected_serial)
            if snapshot != previous and (snapshot is not None or self.result_details == previous):
                self.show_printer_status(
                    selected_serial, keep_scroll=previous is not None and self.result_details == previous,
                )
        skipped_popups = False
        for _ in range(min(MAX_REPORTS_PER_POLL, len(self.alert_reports))):
            serial, report = self.alert_reports[0]
            printer = self.printers.get(serial)
            if printer is not None:
                try:
                    groups = report.active_alerts(self.print_states.get(serial, ""))
                    tasks = self.tasks.store.record_alerts(serial, printer.name, groups)
                except sqlite3.Error:
                    self.tasks.feedback.set("Aguardando para salvar os novos avisos.")
                    break
                if report.state:
                    self.print_states[serial] = report.state
                capacity = max(0, MAX_PENDING_POPUPS - len(self.desktop_alerts.waiting))
                popups = tasks[:capacity]
                self.tasks.hidden_alerts.update(task.id for task in popups)
                self.desktop_alerts.enqueue(popups)
                skipped_popups |= len(popups) < len(tasks)
            self.alert_reports.popleft()
        if skipped_popups:
            self.tasks.refresh()
        self.monitor_timer = self.root.after(200, self.poll_monitor)

    def alert_shown(self, task_id: int):
        try:
            self.tasks.store.mark_notified(task_id)
        except sqlite3.Error:
            # The task is already saved with the detection time.
            pass

    def alert_hidden(self, task_id: int):
        self.tasks.hidden_alerts.discard(task_id)
        self.tasks.refresh()

    def show_printer_status(self, serial, *, keep_scroll=False):
        printer = self.printers[serial]
        snapshot = self.live_snapshots.get(serial)
        title = phrase("{name} · status atual", name=printer.name) if snapshot else "Status da impressora"
        self.show_result(title, snapshot or "", keep_scroll=keep_scroll)

    def show_result(self, title, details="", style="Section.TLabel", *, keep_scroll=False):
        self.result_title.configure(style=style)
        self.status.set(title)
        self.result_details = details
        self.render_result_details()
        if not keep_scroll:
            self.details.yview_moveto(0)

    def render_result_details(self):
        details = self.result_details
        if isinstance(details, PrinterSnapshot):
            details = print_details(details, self.locale.language)
        else:
            details = self.locale.text(details)
        start = self.details.yview()[0]
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        self.details.insert("1.0", details)
        self.details.configure(state="disabled")
        self.details.yview_moveto(start)

    def on_serial_change(self, *_):
        serial = self.fields["serial"].get().strip().upper()
        if serial != self.form_serial:
            self.form_serial = serial
            self.fields["code"].set("")

    def set_busy(self, busy: bool):
        self.busy = busy
        self.dashboard.set_busy(busy)
        state = "disabled" if busy else "!disabled"
        for widget in (self.new_button, self.import_button, self.list):
            widget.state([state])
        self.update_printer_actions()

    def import_from_studio(self):
        self.set_busy(True)
        self.notice.set("Lendo o Bambu Studio e procurando as A1 na rede local…")

        def worker():
            try:
                self.result.put(discover_studio_printers(load_studio_printers()))
            except StudioImportError as exc:
                self.result.put(str(exc))
            except Exception:
                self.result.put("Ocorreu um erro inesperado na importação do Bambu Studio.")

        Thread(target=worker, daemon=True).start()
        self.root.after(100, self.finish_studio_import)

    def finish_studio_import(self):
        try:
            result = self.result.get_nowait()
        except Empty:
            self.root.after(100, self.finish_studio_import)
            return
        self.set_busy(False)
        if isinstance(result, str):
            self.notice.set(result)
            return
        if not result:
            self.notice.set("Nenhuma A1 encontrada na configuração do Bambu Studio. Selecione a impressora no Studio e tente novamente.")
            return
        self.notice.set("")
        self.choose_studio_printer(result)

    def choose_studio_printer(self, printers: list[StudioPrinter]):
        t = self.locale.text
        dialog = tk.Toplevel(self.root)
        dialog.title(t("Importar do Bambu Studio"))
        dialog.transient(self.root)
        panel = ttk.Frame(dialog, padding=14, style="Panel.TFrame")
        panel.pack(fill="both", expand=True)
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(0, weight=1)
        choices = ttk.Treeview(panel, columns=("name", "serial", "address"), show="headings", selectmode="extended", height=8)
        choices.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(panel, orient="vertical", command=choices.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        choices.configure(yscrollcommand=scroll.set)
        for column, label, width in (("name", "Nome", 180), ("serial", "Número de série", 160), ("address", "IP local", 125)):
            choices.heading(column, text=t(label))
            choices.column(column, width=width)

        sources = {printer.serial: printer for printer in printers}
        candidates = {}
        for printer in printers:
            saved = self.printers.get(printer.serial)
            name = saved.name if saved else printer.name or t(phrase("A1 · final {serial}", serial=printer.serial[-6:]))
            address = (saved.address if saved else "") or printer.address
            candidate = StudioPrinter(printer.serial, name, address, printer.access_code)
            candidates[printer.serial] = candidate
            choices.insert("", "end", iid=printer.serial, values=(name, printer.serial, address or t("IP pendente")))

        ttk.Button(panel, text=t("Selecionar todas"), command=lambda: choices.selection_set(*choices.get_children())).grid(
            row=1, column=0, sticky="w", pady=(10, 0),
        )

        use_codes = tk.BooleanVar(dialog, False)
        code_option = ttk.Checkbutton(panel, text=t("Incluir códigos LAN salvos"), variable=use_codes)
        code_option.grid(row=2, column=0, sticky="w", pady=(10, 0))

        def update_actions(_event=None):
            selected = choices.selection()
            single_selection = len(selected) == 1
            fill_button.state(["!disabled" if single_selection else "disabled"])
            save_button.state(["!disabled" if selected else "disabled"])
            if not selected:
                code_option.grid_remove()
                return
            code_option.grid()
            code_available = any(candidates[serial].access_code for serial in selected)
            code_option.state(["!disabled" if code_available else "disabled"])
            code_option.configure(text=t("Incluir códigos LAN salvos" if code_available
                                         else "Código LAN a preencher manualmente"))

        def fill_form(_event=None):
            selected = choices.selection()
            if len(selected) == 1:
                printer = candidates[selected[0]]
                self.fill_studio_printer(printer, use_codes.get())
                dialog.destroy()

        def save_selected():
            selected = choices.selection()
            if not selected:
                return
            try:
                imports = [Printer.from_fields(candidates[serial].name, candidates[serial].address, serial,
                                               allow_missing_address=True) for serial in selected]
                codes = {serial: sources[serial].access_code for serial in selected} if use_codes.get() else None
                self.store.save_many(imports, importing=True, lan_codes=codes)
                self.refresh_list(recheck=selected)
            except ValueError as exc:
                feedback.set(str(exc))
                return
            except (OSError, sqlite3.Error):
                feedback.set("Não foi possível salvar as impressoras selecionadas.")
                return
            pending = sum(not self.printers[printer.serial].address for printer in imports)
            count = len(imports)
            message = phrase("1 cadastro salvo.") if count == 1 else phrase("{count} cadastros salvos.", count=count)
            if pending:
                message = phrase("{first} {second}", first=message, second=phrase("{count} com IP pendente.", count=pending))
            if any(self.monitor_status.get(printer.serial) == (False, MONITOR_NEEDS_CODE) for printer in imports):
                message = phrase("{first} {second}", first=message, second=phrase(MONITOR_NEEDS_CODE))
            self.notice.set(message)
            dialog.destroy()

        actions = ttk.Frame(panel, style="Panel.TFrame")
        actions.grid(row=3, column=0, columnspan=2, sticky="e", pady=(10, 0))
        ttk.Button(actions, text=t("Cancelar"), command=dialog.destroy).pack(side="left", padx=(0, 8))
        fill_button = ttk.Button(actions, text=t("Preencher cadastro"), command=fill_form)
        fill_button.pack(side="left", padx=(0, 8))
        save_button = ttk.Button(actions, text=t("Salvar selecionadas"), command=save_selected, style="Action.TButton")
        save_button.pack(side="left")
        feedback = self.locale.variable(dialog)
        feedback.set(MONITOR_NEEDS_CODE)
        ttk.Label(panel, textvariable=feedback, wraplength=450).grid(row=4, column=0, columnspan=2, sticky="w")
        choices.bind("<<TreeviewSelect>>", update_actions)
        choices.bind("<Double-1>", fill_form)
        dialog.bind("<Return>", fill_form)
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        first = choices.get_children()[0]
        choices.selection_set(first)
        choices.focus(first)
        choices.focus_set()
        update_actions()
        dialog.wait_visibility()
        dialog.grab_set()

    def fill_studio_printer(self, printer: StudioPrinter, use_code: bool):
        self.list.selection_remove(*self.list.selection())
        self.update_printer_actions()
        self.fields["name"].set(printer.name)
        self.fields["address"].set(printer.address)
        self.fields["serial"].set(printer.serial)
        self.fields["code"].set(printer.access_code if use_code else "")
        self.show_result("Nenhum teste executado")
        missing = tuple(field for field in ("address", "code") if not self.fields[field].get())
        notices = {
            ("address",): "Cadastro preenchido. Informe o IP local da A1 antes de testar.",
            ("code",): "Cadastro preenchido. Informe o código LAN da A1 antes de testar.",
            ("address", "code"): "Cadastro preenchido. Informe o IP local e o código LAN da A1 antes de testar.",
        }
        if missing:
            self.notice.set(notices[missing])
            self.entries[missing[0]].focus_set()
        else:
            self.notice.set("Cadastro preenchido. Confira os dados e clique em Testar conexão.")
            self.test_button.focus_set()

    def clear_form(self):
        self.list.selection_remove(*self.list.selection())
        self.update_printer_actions()
        for field in self.fields.values():
            field.set("")
        self.notice.set("")
        self.show_result("Nenhum teste executado")
        self.entries["name"].focus_set()

    def select_printer(self, _event):
        selected = self.list.selection()
        self.update_printer_actions()
        if self.busy:
            return
        if len(selected) != 1:
            self.show_result("Selecione uma impressora para ver o status." if selected else "Nenhum teste executado")
            return
        printer = self.printers[selected[0]]
        self.show_printer_status(printer.serial)
        if all(self.fields[field].get() == getattr(printer, field) for field in ("name", "address", "serial")):
            if not self.fields["code"].get():
                self.load_saved_lan_code(printer.serial)
            return
        self.fields["name"].set(printer.name)
        self.fields["address"].set(printer.address)
        self.fields["serial"].set(printer.serial)
        self.notice.set("")
        self.load_saved_lan_code(printer.serial)

    def load_saved_lan_code(self, serial: str):
        try:
            self.fields["code"].set(self.store.lan_code(serial))
        except (OSError, sqlite3.Error, ValueError):
            self.fields["code"].set("")
            self.notice.set("Digite o código LAN e salve o cadastro novamente para atualizá-lo neste computador.")

    def select_all_printers(self, _event=None):
        if not self.busy:
            self.list.selection_set(*self.list.get_children())
        return "break"

    def update_printer_actions(self):
        count = len(self.list.selection())
        form_state = "disabled" if self.busy or count > 1 else "!disabled"
        for widget in (*self.entries.values(), self.save_button, self.test_button):
            widget.state([form_state])
        self.select_all_button.state(["disabled" if self.busy or not self.printers else "!disabled"])
        self.forget_button.state(["disabled" if self.busy or not count else "!disabled"])
        self.forget_button.localized_text.set(
            phrase("Esquecer selecionadas ({count})", count=count) if count > 1 else "Esquecer impressora",
        )
        self.show_monitor_status()

    def forget_selected_printers(self):
        selected = self.list.selection()
        if self.busy or not selected:
            return
        t = self.locale.text
        count = len(selected)
        if count == 1:
            printer = self.printers[selected[0]]
            title = "Esquecer impressora"
            question = phrase("Remover “{name}” dos cadastros do Bambu Alertas?", name=printer.name)
            detail = t(phrase("Número de série {serial}", serial=printer.serial))
            success = phrase("Cadastro de “{name}” removido.", name=printer.name)
        else:
            title = "Esquecer impressoras"
            question = phrase("Remover {count} cadastros do Bambu Alertas?", count=count)
            detail = "\n".join(
                t(phrase("{name} · série {serial}", name=self.printers[serial].name, serial=serial[-6:]))
                for serial in selected[:5]
            )
            if count > 5:
                detail += "\n" + t(phrase("E mais {count}.", count=count - 5))
            success = phrase("{count} cadastros removidos.", count=count)
        confirmed = messagebox.askyesno(
            t(title),
            t(question),
            detail=f"{detail}\n\n{t('A remoção também apaga os códigos LAN salvos no Bambu Alertas.')}",
            default=messagebox.NO,
            parent=self.root,
        )
        if not confirmed:
            return
        try:
            cleaned = self.store.forget(*selected)
        except (OSError, sqlite3.Error):
            self.notice.set("Não foi possível remover a seleção. Tente novamente.")
            return
        for serial in selected:
            del self.printers[serial]
            self.clear_connection_check(serial)
        self.list.delete(*selected)
        self.sync_monitors()
        self.update_printer_actions()
        if self.form_serial in selected:
            self.clear_form()
        if not cleaned:
            success = "Cadastros removidos. Alguns códigos ainda aguardam remoção nas Chaves do macOS."
        self.notice.set(success)

    def check_pending_credentials(self):
        try:
            cleaned = self.store.cleanup_pending_credentials()
        except sqlite3.Error:
            cleaned = False
        if not cleaned:
            self.notice.set("Alguns códigos ainda aguardam remoção nas Chaves do macOS.")

    def form_printer(self, *, allow_missing_address: bool = False) -> Printer:
        return Printer.from_fields(
            self.fields["name"].get(), self.fields["address"].get(), self.fields["serial"].get(),
            allow_missing_address=allow_missing_address,
        )

    def save_printer(self):
        access_code = self.fields["code"].get().strip()
        try:
            printer = self.form_printer(allow_missing_address=True)
            self.store.save(printer, lan_code=access_code)
            self.refresh_list(recheck=(printer.serial,))
        except ValueError as exc:
            self.notice.set(str(exc))
            return
        except (OSError, sqlite3.Error):
            self.notice.set("Não foi possível salvar o cadastro neste computador.")
            return
        self.fields["name"].set(printer.name)
        self.fields["address"].set(printer.address)
        self.fields["serial"].set(printer.serial)
        self.list.selection_set(printer.serial)
        self.list.see(printer.serial)
        self.load_saved_lan_code(printer.serial)
        message = phrase("Cadastro e código LAN salvos." if self.fields["code"].get() else "Cadastro salvo.")
        if not printer.address:
            message = phrase("{first} {second}", first=message, second=phrase("Preencha o IP local para testar a conexão."))
        elif not self.fields["code"].get():
            message = phrase("{first} {second}", first=message, second=phrase(MONITOR_NEEDS_CODE))
        self.notice.set(message)
        self.check_pending_credentials()

    def start_test(self):
        try:
            printer = self.form_printer()
        except ValueError as exc:
            self.show_result("Confira o cadastro", str(exc), "Error.TLabel")
            return
        access_code = self.fields["code"].get().strip()
        self.show_result(phrase("Consultando {name}…", name=printer.name))
        self.testing = True
        self.set_busy(True)
        stopping = self.monitor.pause(printer.serial)
        if stopping is not None:
            self.monitor_status[printer.serial] = (False, "Aguardando o teste de conexão.")
            self.show_monitor_status()

        def worker():
            if stopping is not None:
                stopping.join()
            try:
                self.result.put(test_connection(printer, access_code))
            except ConnectionTestError as exc:
                self.result.put(exc.message)
            except Exception:
                self.result.put("Ocorreu um erro inesperado durante o teste de conexão.")

        Thread(target=worker, daemon=True).start()
        self.root.after(100, self.finish_test, printer)

    def finish_test(self, printer):
        try:
            result = self.result.get_nowait()
        except Empty:
            self.root.after(100, self.finish_test, printer)
            return
        self.testing = False
        self.set_busy(False)
        self.sync_monitors()
        if isinstance(result, PrinterSnapshot):
            if printer.serial in self.printers:
                if len(self.alert_reports) < MAX_PENDING_REPORTS:
                    self.alert_reports.append((printer.serial, Report.from_snapshot(result)))
                else:
                    self.monitor_overflow = True
            self.show_result(
                phrase("{name} · estado recebido às {time}", name=printer.name, time=f"{datetime.now():%H:%M:%S}"),
                result,
                "Result.TLabel",
            )
        else:
            self.show_result(phrase("{name} · teste sem retorno", name=printer.name), result, "Error.TLabel")


def main():
    root = tk.Tk()
    try:
        store = PrinterStore.local()
        PrinterApp(root, store)
    except (OSError, sqlite3.Error):
        root.withdraw()
        messagebox.showerror("Bambu Alertas", "Não foi possível abrir os dados locais do aplicativo.", parent=root)
        root.destroy()
        return
    root.mainloop()


if __name__ == "__main__":
    main()
