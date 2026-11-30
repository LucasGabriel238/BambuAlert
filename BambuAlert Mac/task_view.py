import sqlite3
import tkinter as tk
from datetime import datetime
from time import time
from tkinter import ttk

from error_catalog import load_error_messages, localize_task_title
from localization import DEFAULT_LANGUAGE, Localizer, phrase, translate
from tasks import Task, TaskStore


HISTORY_CLEANUP_INTERVAL_MS = 60 * 60 * 1000
HISTORY_CLEANUP_RETRY_MS = 60 * 1000


def elapsed_text(seconds: float, language: str = DEFAULT_LANGUAGE) -> str:
    minutes, seconds = divmod(max(0, int(seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    days, hours = divmod(hours, 24)
    if days:
        return translate(phrase("{days} d {hours} h", days=days, hours=hours), language)
    if hours:
        return translate(phrase("{hours} h {minutes} min", hours=hours, minutes=minutes), language)
    if minutes:
        return translate(phrase("{minutes} min", minutes=minutes), language)
    return translate(phrase("{seconds} s", seconds=seconds), language)


class TaskView(ttk.Frame):
    def __init__(self, parent, store: TaskStore, locale: Localizer | None = None):
        super().__init__(parent, style="Panel.TFrame", padding=16)
        self.store = store
        self.locale = locale or Localizer()
        self.rows: list[Task] = []
        self.hidden_alerts: set[int] = set()
        self.view = tk.StringVar(self, "pending")
        self.feedback = self.locale.variable(self)
        self.monitor_summary = self.locale.variable(self)
        self.description = tk.StringVar(self)

        filters = ttk.Frame(self, style="Panel.TFrame")
        filters.pack(fill="x", pady=(0, 12))
        widget = self.locale.widget
        widget(ttk.Radiobutton, filters, text="Pendentes", value="pending", variable=self.view, command=self.refresh).pack(
            side="left", padx=(0, 16),
        )
        widget(ttk.Radiobutton, filters, text="Histórico", value="history", variable=self.view, command=self.refresh).pack(
            side="left",
        )
        ttk.Label(filters, textvariable=self.monitor_summary).pack(side="right")

        body = ttk.Frame(self, style="Panel.TFrame")
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        self.table = ttk.Treeview(body, columns=("title", "printer", "time"), show="headings", selectmode="browse")
        self.table.grid(row=0, column=0, sticky="nsew")
        self.table.column("title", width=300, minwidth=180)
        self.table.column("printer", width=190, minwidth=120)
        self.table.column("time", width=155, minwidth=125, stretch=False)
        self.table.bind("<<TreeviewSelect>>", self.update_action)
        scroll = ttk.Scrollbar(body, orient="vertical", command=self.table.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.table.configure(yscrollcommand=scroll.set)
        self.empty = ttk.Label(body)

        ttk.Label(self, textvariable=self.description, wraplength=710, justify="left").pack(fill="x", pady=(8, 0))
        footer = ttk.Frame(self, style="Panel.TFrame")
        footer.pack(fill="x", pady=(12, 0))
        ttk.Label(footer, textvariable=self.feedback).pack(side="left")
        self.complete_button = widget(
            ttk.Button, footer, text="Tarefa concluída", style="Action.TButton", command=self.complete_selected,
        )
        self.complete_button.pack(side="right")

        self.render_language()
        self.timer = self.after(1000, self.refresh_elapsed)
        self.history_timer = self.after_idle(self.purge_history)
        self.bind("<Destroy>", self.cancel_timers, add="+")

    def render_language(self):
        self.table.heading("title", text=self.locale.text("Tarefa"))
        self.table.heading("printer", text=self.locale.text("Impressora"))
        self.refresh(reset_feedback=False)

    def refresh(self, *, reset_feedback=True):
        language = self.locale.language
        t = self.locale.text
        completed = self.view.get() == "history"
        selected = self.table.selection()
        if reset_feedback:
            self.feedback.set("")
        self.table.heading("time", text=t("Concluída em" if completed else "Pendente há"))
        self.table.delete(*self.table.get_children())
        try:
            self.rows = [task for task in self.store.list_tasks(completed=completed) if task.id not in self.hidden_alerts]
        except sqlite3.Error:
            self.rows = []
            self.empty.configure(text=t("Não foi possível carregar as tarefas."))
        else:
            self.empty.configure(text=t("O histórico está vazio." if completed else "Nenhuma tarefa pendente."))

        now = time()
        date_format = {"en": "%Y-%m-%d %H:%M", "zh-CN": "%Y年%m月%d日 %H:%M"}.get(language, "%d/%m/%Y %H:%M")
        error_messages = load_error_messages(language) if self.rows and language != DEFAULT_LANGUAGE else {}
        for task in self.rows:
            when = elapsed_text(now - task.notified_at, language) if task.completed_at is None else (
                datetime.fromtimestamp(task.completed_at).strftime(date_format)
            )
            title = localize_task_title(task.title, language, error_messages)
            self.table.insert("", "end", iid=str(task.id), values=(title, task.printer_name, when))
        if self.rows:
            self.empty.place_forget()
        else:
            self.empty.place(relx=0.5, rely=0.5, anchor="center")
        if selected and self.table.exists(selected[0]):
            self.table.selection_set(selected[0])
        if completed:
            self.complete_button.pack_forget()
        else:
            self.complete_button.pack(side="right")
        self.update_action()

    def update_action(self, _event=None):
        selected = self.table.selection()
        can_complete = self.view.get() == "pending" and bool(selected)
        self.complete_button.state(["!disabled" if can_complete else "disabled"])
        self.description.set(self.table.set(selected[0], "title") if selected else "")

    def complete_selected(self):
        selected = self.table.selection()
        if self.view.get() != "pending" or not selected:
            return
        try:
            self.store.complete(int(selected[0]))
        except sqlite3.Error:
            self.feedback.set("Não foi possível concluir a tarefa. Tente novamente.")
            return
        self.refresh()
        self.feedback.set("Tarefa movida para o histórico.")

    def refresh_elapsed(self):
        if self.view.get() == "pending":
            now = time()
            for task in self.rows:
                self.table.set(str(task.id), "time", elapsed_text(now - task.notified_at, self.locale.language))
        self.timer = self.after(1000, self.refresh_elapsed)

    def purge_history(self):
        try:
            self.store.purge_expired_history()
        except sqlite3.Error:
            delay = HISTORY_CLEANUP_RETRY_MS
        else:
            delay = HISTORY_CLEANUP_INTERVAL_MS
            if self.view.get() == "history":
                self.refresh(reset_feedback=False)
        self.history_timer = self.after(delay, self.purge_history)

    def cancel_timers(self, _event):
        self.after_cancel(self.timer)
        self.after_cancel(self.history_timer)
