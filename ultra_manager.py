# -*- coding: utf-8 -*-
"""Giao diện desktop Google AI Ultra & Pro Trial Manager."""

import contextlib
import json
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from google_one_queue import GoogleOneQueue
import ultra_core
from ultra_session import UltraSession

HERE = Path(__file__).resolve().parent
DONATE_IMAGE_PATH = HERE / "assets" / "donate_qr.png"
DONATE_PREFS_PATH = HERE / ".donate_prefs.json"
DONATE_BANK = "TPBank"
DONATE_ACCOUNT_NAME = "BUI LE ANH VU"
DONATE_ACCOUNT_NUMBER = "0263 4039 401"
DONATE_ACCOUNT_RAW = "02634039401"
SUPPORT_CONTACT = "Cần hỗ trợ liên hệ: Tele @vubla1205"


class EventLog:
    def __init__(self, events):
        self.events = events

    def write(self, text):
        if text.strip():
            self.events.put(("log", text.rstrip()))
        return len(text)

    def flush(self):
        pass


class SessionWorker:
    """Chạy toàn bộ tác vụ ADB/Frida tuần tự ngoài luồng UI Tk."""

    def __init__(self, session, discovery, env_checker=ultra_core.run_env_check):
        self.session = session
        self.discovery = discovery
        self.env_checker = env_checker
        self.commands = queue.Queue()
        self.events = queue.Queue()
        self.thread = threading.Thread(target=self.run, name="ultra-session", daemon=True)
        self.thread.start()

    def submit(self, command, argument=None):
        self.commands.put((command, argument))

    def run(self):
        while True:
            command, argument = self.commands.get()
            try:
                with contextlib.redirect_stdout(EventLog(self.events)), contextlib.redirect_stderr(EventLog(self.events)):
                    if command == "devices":
                        result = self.discovery()
                    elif command == "env_check":
                        result = self.env_checker(argument)
                    elif command == "scan":
                        result = self.session.scan(**argument)
                    elif command == "checkout":
                        result = self.session.open_checkout_keys(**argument)
                    elif command == "remove_account":
                        result = self.session.remove_accounts(**argument)
                    elif command == "finish":
                        result = self.session.finish()
                    elif command == "close":
                        result = self.session.close()
                    else:
                        raise ValueError("Lệnh không hợp lệ: %s" % command)
                self.events.put((command, result))
            except (Exception, SystemExit) as exc:
                self.events.put(("error", (command, str(exc), self.session.checkout_pending)))
            if command == "close":
                self.events.put(("closed", None))
                return


class UltraManager:
    BG = "#f3f5fa"
    DRAG_BG = "#e8effc"
    ULTRA_BG = "#fff8e6"
    ULTRA_DRAG_BG = "#ffefc7"
    INK = "#192944"
    MUTED = "#56647b"
    ACCENT = "#294d91"
    ULTRA_INK = "#9a4d00"
    PRO_INK = "#1b5e3c"
    ERROR_INK = "#9d2635"

    def __init__(
        self,
        root,
        session=None,
        discovery=ultra_core.list_device_infos,
        env_checker=ultra_core.run_env_check,
        auto_refresh=True,
        show_donate_on_start=None,
    ):
        self.root = root
        self.worker = SessionWorker(session or UltraSession(), discovery, env_checker=env_checker)
        self.google_one_queue = GoogleOneQueue(root)
        self.busy = False
        self.pending_operations = 0
        self.closing = False
        self.pending = False
        self.checkout_in_flight = False
        self.close_requested = False
        self.active = False

        self.offers = []
        self.skipped = []
        self.row_frames = []
        self.check_vars = []
        self.check_offer_indices = []
        self.check_buttons = []
        self.product_labels = []
        self.dragged_frame = None

        self.device_label_to_serial = {}
        self.device_accounts_map = {}
        self.silent_device_refresh = False
        self.logs = []
        self.log_window = None
        self.log_text = None
        self.donate_window = None
        self.donate_image = None
        self.donate_status = None
        self.donate_hide_var = None

        self.device_display = tk.StringVar()
        self.mode_var = tk.StringVar(value=ultra_core.MODE_ULTRA_30TB)
        self.exclude_15_18_var = tk.BooleanVar(value=True)
        self.ultra_last_var = tk.BooleanVar(value=True)
        self.extra_skus_var = tk.StringVar(value="")
        self.count = tk.StringVar(value="0 gói / 0 đã chọn")
        self.summary_var = tk.StringVar(value="Chưa có dữ liệu gói. Hãy chọn thiết bị và bấm Quét gói.")
        self.selection_note = tk.StringVar()
        self.status = tk.StringVar(value="Đang khởi tạo. Bấm Làm mới thiết bị hoặc Quét gói để bắt đầu.")

        root.title("Google AI Ultra Manager")
        root.geometry("1140x820")
        root.minsize(900, 620)
        root.configure(background=self.BG)
        root.protocol("WM_DELETE_WINDOW", self.close)

        self.configure_style()
        self.build()
        self.update_controls()
        self.poll_id = root.after(80, self.poll)
        self.refresh_id = None
        self.donate_id = None
        if auto_refresh:
            self.refresh_id = root.after(150, self.refresh_devices)
        if show_donate_on_start is None:
            show_donate_on_start = auto_refresh
        if show_donate_on_start and self._should_show_donate_on_start():
            self.donate_id = root.after(350, self.show_donate)

    def configure_style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", font=("Segoe UI", 10), foreground=self.INK)
        style.configure("TFrame", background=self.BG)
        style.configure("TLabel", background=self.BG)
        style.configure("TRadiobutton", background="white", foreground=self.INK)
        style.configure("TCheckbutton", background="white", foreground=self.INK)

        style.configure("Card.TFrame", background="white")
        style.configure("Card.TLabel", background="white", foreground=self.INK)
        style.configure("CardMuted.TLabel", background="white", foreground=self.MUTED)
        style.configure("Section.TLabel", background="white", font=("Segoe UI", 11, "bold"), foreground=self.INK)
        style.configure("Muted.TLabel", foreground=self.MUTED)

        style.configure("Ultra.TFrame", background=self.ULTRA_BG)
        style.configure("Ultra.TLabel", background=self.ULTRA_BG, foreground=self.INK)
        style.configure("UltraBadge.TLabel", background=self.ULTRA_BG, foreground=self.ULTRA_INK,
                        font=("Segoe UI", 9, "bold"))
        style.configure("ProBadge.TLabel", background="white", foreground=self.PRO_INK,
                        font=("Segoe UI", 9, "bold"))

        style.configure("Drag.TFrame", background=self.DRAG_BG)
        style.configure("Drag.TLabel", background=self.DRAG_BG, foreground=self.INK)
        style.configure("DragMuted.TLabel", background=self.DRAG_BG, foreground=self.MUTED)
        style.configure("DragProBadge.TLabel", background=self.DRAG_BG, foreground=self.PRO_INK,
                        font=("Segoe UI", 9, "bold"))

        style.configure("DragUltra.TFrame", background=self.ULTRA_DRAG_BG)
        style.configure("DragUltra.TLabel", background=self.ULTRA_DRAG_BG, foreground=self.INK)
        style.configure("DragUltraMuted.TLabel", background=self.ULTRA_DRAG_BG, foreground=self.MUTED)
        style.configure("DragUltraBadge.TLabel", background=self.ULTRA_DRAG_BG, foreground=self.ULTRA_INK,
                        font=("Segoe UI", 9, "bold"))

        style.configure("TButton", padding=(12, 6), background="#e8edf6", borderwidth=0)
        style.map("TButton", background=[("active", "#dbe4f4")], foreground=[("disabled", "#7b8495")])
        style.configure("Primary.TButton", background=self.ACCENT, foreground="white", font=("Segoe UI", 10, "bold"))
        style.map(
            "Primary.TButton",
            background=[("disabled", "#dce3ef"), ("active", "#1e3e7b")],
            foreground=[("disabled", "#66758c"), ("!disabled", "white")],
        )
        style.configure("Danger.TButton", background="#fbe9eb", foreground=self.ERROR_INK, font=("Segoe UI", 10, "bold"))
        style.map(
            "Danger.TButton",
            background=[("disabled", "#f4eaec"), ("active", "#f6d5d9")],
            foreground=[("disabled", "#a37b80"), ("!disabled", self.ERROR_INK)],
        )
        style.configure("Donate.TButton", background="#fff3d6", foreground=self.ULTRA_INK, font=("Segoe UI", 10, "bold"))
        style.map(
            "Donate.TButton",
            background=[("active", "#ffe5a8")],
            foreground=[("!disabled", self.ULTRA_INK)],
        )
        style.configure("TCombobox", padding=6)
        style.configure("Offer.TCheckbutton", background="white", padding=6, indicatorsize=17)
        style.configure("DragOffer.TCheckbutton", background=self.DRAG_BG, padding=6, indicatorsize=17)
        style.configure("UltraOffer.TCheckbutton", background=self.ULTRA_BG, padding=6, indicatorsize=17)
        style.configure("DragUltraOffer.TCheckbutton", background=self.ULTRA_DRAG_BG, padding=6, indicatorsize=17)
        style.configure("CompactOffer.TCheckbutton", background="white", padding=2, indicatorsize=16)
        style.configure("CompactDragOffer.TCheckbutton", background=self.DRAG_BG, padding=2, indicatorsize=16)
        style.configure("CompactUltraOffer.TCheckbutton", background=self.ULTRA_BG, padding=2, indicatorsize=16)
        style.configure("CompactDragUltraOffer.TCheckbutton", background=self.ULTRA_DRAG_BG, padding=2, indicatorsize=16)
        style.configure("Row.TSeparator", background="#e2e7f0")
        style.configure("Horizontal.TProgressbar", troughcolor=self.BG, background=self.ACCENT, borderwidth=0)
        style.configure(
            "Header.TLabel",
            background="#eaf0f8",
            foreground=self.INK,
            padding=(10, 8),
            font=("Segoe UI", 10, "bold"),
        )

    def build(self):
        shell = ttk.Frame(self.root, padding=(20, 12))
        shell.pack(fill="both", expand=True)
        shell.columnconfigure(0, weight=1)
        shell.rowconfigure(3, weight=1)

        # Header
        heading = ttk.Frame(shell)
        heading.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        heading.columnconfigure(0, weight=1)
        ttk.Label(heading, text="Google AI Ultra Manager", font=("Segoe UI", 22, "bold")).grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            heading,
            text="Quét Pro Trial miễn phí + Google AI Ultra qua Billing 9.1.0, sắp xếp thứ tự và mở Play Checkout một lần.",
            style="Muted.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))
        self.donate_button = ttk.Button(
            heading,
            text="Donate (QR)",
            style="Donate.TButton",
            command=self.show_donate,
        )
        self.donate_button.grid(row=0, column=1, rowspan=2, sticky="e", padx=(12, 0))

        # Device card
        device_card = ttk.Frame(shell, style="Card.TFrame", padding=10)
        device_card.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        device_card.columnconfigure(0, weight=1)
        ttk.Label(device_card, text="Thiết bị & Môi trường", style="Section.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 6)
        )
        self.device_combo = ttk.Combobox(device_card, textvariable=self.device_display, state="readonly")
        self.device_combo.grid(row=1, column=0, sticky="ew", padx=(0, 10))
        self.device_combo.bind("<<ComboboxSelected>>", lambda _event: self.update_controls())
        self.refresh_button = ttk.Button(device_card, text="Làm mới thiết bị", command=self.refresh_devices)
        self.refresh_button.grid(row=1, column=1, padx=(0, 8))
        self.env_button = ttk.Button(device_card, text="Kiểm tra môi trường", command=self.check_environment)
        self.env_button.grid(row=1, column=2, padx=(0, 8))
        self.remove_account_button = ttk.Button(
            device_card,
            text="Xóa tài khoản",
            style="Danger.TButton",
            command=self.remove_account,
        )
        self.remove_account_button.grid(row=1, column=3, padx=(0, 8))
        ttk.Button(device_card, text="Xem nhật ký", command=self.show_log).grid(row=1, column=4)
        ttk.Label(
            device_card,
            text="Thiết bị đầu tiên tự động được chọn. Giữ nguyên tài khoản Google trên giả lập đến khi kết thúc phiên.",
            style="CardMuted.TLabel",
        ).grid(row=2, column=0, columnspan=5, sticky="w", pady=(6, 0))

        # Mode & options card
        options_card = ttk.Frame(shell, style="Card.TFrame", padding=10)
        options_card.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        options_card.columnconfigure(1, weight=1)

        ttk.Label(options_card, text="Chế độ & Tùy chọn quét", style="Section.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 8)
        )
        modes_row = ttk.Frame(options_card, style="Card.TFrame")
        modes_row.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(0, 6))
        ttk.Radiobutton(
            modes_row,
            text="Ultra 30 TB + Pro Trial (g1.ai.pro)",
            value=ultra_core.MODE_ULTRA_30TB,
            variable=self.mode_var,
        ).pack(side="left", padx=(0, 18))
        ttk.Radiobutton(
            modes_row,
            text="Ultra 20 TB + Pro Trial (g1.20tb.v2)",
            value=ultra_core.MODE_ULTRA_20TB,
            variable=self.mode_var,
        ).pack(side="left", padx=(0, 18))
        ttk.Radiobutton(
            modes_row,
            text="Chỉ Pro Trial ($0)",
            value=ultra_core.MODE_PRO_ONLY,
            variable=self.mode_var,
        ).pack(side="left")

        flags_row = ttk.Frame(options_card, style="Card.TFrame")
        flags_row.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(2, 6))
        ttk.Checkbutton(
            flags_row,
            text="Lọc bỏ gói 15/18 tháng (khuyến nghị)",
            variable=self.exclude_15_18_var,
        ).pack(side="left", padx=(0, 20))
        ttk.Checkbutton(
            flags_row,
            text="Luôn đặt Ultra ở cuối đơn (để Play nhận tier Ultra)",
            variable=self.ultra_last_var,
            command=self.update_controls,
        ).pack(side="left")

        ttk.Label(options_card, text="SKU bổ sung (tùy chọn):", style="CardMuted.TLabel").grid(
            row=3, column=0, sticky="w", padx=(0, 8)
        )
        self.extra_skus_entry = ttk.Entry(options_card, textvariable=self.extra_skus_var)
        self.extra_skus_entry.grid(row=3, column=1, columnspan=2, sticky="ew")

        # Offer list card
        offer_card = ttk.Frame(shell, style="Card.TFrame", padding=12)
        offer_card.grid(row=3, column=0, sticky="nsew")
        offer_card.columnconfigure(0, weight=1)
        offer_card.rowconfigure(2, weight=1)

        toolbar = ttk.Frame(offer_card, style="Card.TFrame")
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        ttk.Label(toolbar, text="Danh sách gói khả dụng", style="Section.TLabel").pack(side="left")
        ttk.Label(toolbar, textvariable=self.count, style="CardMuted.TLabel").pack(side="right")

        actions = ttk.Frame(offer_card, style="Card.TFrame")
        actions.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        self.all_button = ttk.Button(actions, text="Chọn tất cả", command=lambda: self.select_all(True))
        self.all_button.pack(side="left", padx=(0, 6))
        self.none_button = ttk.Button(actions, text="Bỏ chọn", command=lambda: self.select_all(False))
        self.none_button.pack(side="left", padx=(0, 6))
        self.pro_only_button = ttk.Button(actions, text="Chỉ chọn Pro", command=self.select_pro_only)
        self.pro_only_button.pack(side="left", padx=(0, 6))
        self.ultra_last_button = ttk.Button(actions, text="Đẩy Ultra xuống cuối", command=self.move_ultra_to_bottom)
        self.ultra_last_button.pack(side="left")
        ttk.Button(actions, text="Hàng đợi Google One", command=self.google_one_queue.show).pack(side="right")

        table = ttk.Frame(offer_card, style="Card.TFrame")
        table.grid(row=2, column=0, sticky="nsew")
        table.columnconfigure(0, weight=1)
        table.rowconfigure(1, weight=1)

        header = ttk.Frame(table)
        header.grid(row=0, column=0, sticky="ew")
        self.configure_columns(header)
        for col, name in enumerate(("Chọn", "Loại", "Thời hạn", "Giá kỳ đầu", "SKU / Offer ID")):
            ttk.Label(header, text=name, style="Header.TLabel").grid(row=0, column=col, sticky="ew")

        self.canvas = tk.Canvas(
            table,
            background="white",
            highlightthickness=1,
            highlightbackground="#dbe2ed",
            height=220,
        )
        self.canvas.grid(row=1, column=0, sticky="nsew")
        self.table_scrollbar = ttk.Scrollbar(table, orient="vertical", command=self.canvas.yview)
        self.table_scrollbar.grid(row=1, column=1, sticky="ns")
        self.canvas.configure(yscrollcommand=self.table_scrollbar.set)
        self.rows = ttk.Frame(self.canvas, style="Card.TFrame")
        self.rows.columnconfigure(0, weight=1)
        self.rows_window = self.canvas.create_window((0, 0), window=self.rows, anchor="nw")
        self.rows.bind("<Configure>", self._update_table_scroll)
        self.canvas.bind("<Configure>", self.resize_table)
        self.root.bind("<MouseWheel>", self.scroll_table, add=True)

        self.empty = ttk.Label(
            self.canvas,
            text="Chưa có dữ liệu gói\n\nChọn thiết bị, chọn chế độ và bấm Quét gói.",
            style="CardMuted.TLabel",
            justify="center",
            anchor="center",
        )
        self.empty.place(relx=0.5, rely=0.5, anchor="center")

        self.summary_label = ttk.Label(
            offer_card,
            textvariable=self.summary_var,
            style="Card.TLabel",
            font=("Segoe UI", 10, "bold"),
            wraplength=960,
        )
        self.summary_label.grid(row=3, column=0, sticky="w", pady=(10, 2))
        ttk.Label(
            offer_card,
            textvariable=self.selection_note,
            style="CardMuted.TLabel",
            wraplength=960,
        ).grid(row=4, column=0, sticky="w")

        # Footer
        footer = ttk.Frame(shell)
        footer.grid(row=4, column=0, sticky="ew", pady=(12, 0))
        self.scan_button = ttk.Button(footer, text="Quét gói", command=self.scan)
        self.scan_button.pack(side="left", padx=(0, 8))
        self.checkout_button = ttk.Button(
            footer,
            text="Mở thanh toán",
            style="Primary.TButton",
            command=self.checkout,
        )
        self.checkout_button.pack(side="left")
        self.finish_button = ttk.Button(footer, text="Kết thúc phiên", command=self.finish)
        self.finish_button.pack(side="right")

        self.progress = ttk.Progressbar(shell, mode="indeterminate")
        self.progress.grid(row=5, column=0, sticky="ew", pady=(10, 4))
        self.progress.grid_remove()

        self.status_label = ttk.Label(shell, textvariable=self.status, wraplength=960)
        self.status_label.grid(row=6, column=0, sticky="ew", pady=(4, 0))
        shell.bind("<Configure>", lambda event: self._update_wraplengths(event.width))
        ttk.Label(
            shell,
            text="Lưu ý: Công cụ chỉ gửi giỏ hàng và mở màn hình thanh toán Google Play. Bạn tự kiểm tra giá và bấm Đăng ký trên giả lập.  |  " + SUPPORT_CONTACT,
            style="Muted.TLabel",
            wraplength=960,
        ).grid(row=7, column=0, sticky="w", pady=(4, 0))

    def _update_wraplengths(self, width):
        wrap = max(320, width - 64)
        self.status_label.configure(wraplength=wrap)
        self.summary_label.configure(wraplength=wrap)

    @staticmethod
    def configure_columns(widget):
        for column, width in enumerate((95, 88, 150, 140)):
            widget.columnconfigure(column, minsize=width)
        widget.columnconfigure(4, weight=1)

    def resize_table(self, event):
        self.canvas.itemconfigure(self.rows_window, width=event.width)
        wrap = max(200, event.width - 500)
        for label in self.product_labels:
            label.configure(wraplength=wrap)
        self._update_table_scroll()

    def _update_table_scroll(self, _event=None):
        bbox = self.canvas.bbox("all")
        if bbox:
            self.canvas.configure(scrollregion=bbox)
        req_h = self.rows.winfo_reqheight()
        vis_h = max(self.canvas.winfo_height(), int(float(self.canvas.cget("height"))))
        if self.offers and req_h > vis_h + 2:
            self.table_scrollbar.grid()
        else:
            self.table_scrollbar.grid_remove()

    def _auto_resize_offer_list(self):
        self.rows.update_idletasks()
        self.root.update_idletasks()
        req_rows_h = self.rows.winfo_reqheight() if self.offers else 220
        screen_h = max(720, self.root.winfo_screenheight())
        max_win_h = max(660, screen_h - 90)
        win_h = self.root.winfo_height()
        canvas_h = self.canvas.winfo_height()
        if win_h > 100 and canvas_h > 50 and win_h > canvas_h:
            chrome_h = win_h - canvas_h
        else:
            chrome_h = 500
        max_canvas_h = max(220, max_win_h - chrome_h)
        desired_canvas_h = max(220, min(req_rows_h + 8, max_canvas_h))
        self.canvas.configure(height=desired_canvas_h)

        if self.root.state() == "normal" and self.root.winfo_viewable():
            desired_win_h = max(620, min(max_win_h, chrome_h + desired_canvas_h))
            cur_w = max(self.root.winfo_width(), 1140)
            cur_x = self.root.winfo_x()
            cur_y = max(0, min(self.root.winfo_y(), max(0, screen_h - desired_win_h - 48)))
            self.root.geometry("%dx%d+%d+%d" % (cur_w, desired_win_h, cur_x, cur_y))

        self.root.update_idletasks()
        self._update_table_scroll()

    def scroll_table(self, event):
        widget = self.root.winfo_containing(event.x_root, event.y_root)
        if widget and (widget == self.canvas or str(widget).startswith(str(self.rows))):
            self.canvas.yview_scroll(-int(event.delta / 120), "units")

    def current_serial(self):
        display = self.device_display.get().strip()
        if not display:
            return ""
        if display in self.device_label_to_serial:
            return self.device_label_to_serial[display]
        return display.split(" — ", 1)[0].strip()

    def selected_indices(self):
        return [offer_index for offer_index, value in zip(self.check_offer_indices, self.check_vars) if value.get()]

    def update_controls(self):
        self.device_combo.configure(state="readonly")
        if self.pending or self.checkout_in_flight:
            note = "Thứ tự và lựa chọn trên bảng vẫn chỉnh được, nhưng không ảnh hưởng đến màn hình thanh toán đã mở."
        else:
            note = "Kéo thả dòng (hoặc Alt+Up / Alt+Down) để đổi thứ tự đăng ký. Bỏ tick nếu không muốn gộp gói đó."
        self.selection_note.set(note)

        selected = self.selected_indices()
        self.count.set("%d gói / %d đã chọn" % (len(self.offers), len(selected)))

        selected_offers = [self.offers[i] for i in selected]
        pro_count = sum(1 for item in selected_offers if item.get("kind") != "ultra")
        ultras = [item for item in selected_offers if item.get("kind") == "ultra"]

        if not self.offers:
            summary = "Chưa có dữ liệu gói. Hãy chọn thiết bị và bấm Quét gói."
        elif not selected_offers:
            summary = "Chưa chọn gói nào. Hãy tick ít nhất 1 gói để mở thanh toán."
        elif ultras:
            ultra_last_item = ultras[-1]
            summary = (
                "Đơn dự kiến: %d Pro Trial (0đ) + %d Ultra (%s) — Hôm nay thanh toán: %s"
                % (pro_count, len(ultras), ultra_last_item["product"], ultra_last_item["formatted"])
            )
            if not self.ultra_last_var.get() and selected_offers[-1].get("kind") != "ultra":
                summary += "  [Cảnh báo: Ultra chưa ở cuối đơn!]"
        else:
            summary = "Đơn dự kiến: %d Pro Trial — Hôm nay thanh toán: US$0.00 (không kèm Ultra)" % pro_count

        if self.skipped:
            summary += "  |  Đã lọc bỏ %d gói 15/18 tháng" % len(self.skipped)
        self.summary_var.set(summary)

        queue_map = {}
        for i in selected:
            offer = self.offers[i]
            dur = ultra_core.months_label(offer["months"]) if offer["months"] > 0 else offer["formatted"]
            if offer.get("kind") == "ultra":
                dur = "ULTRA (%s)" % offer["formatted"]
            queue_map[(offer["product"], offer["offerId"])] = dur
        self.google_one_queue.refresh(queue_map)

    def set_status(self, text, error=False):
        self.status.set(text)
        self.status_label.configure(foreground=self.ERROR_INK if error else self.INK)

    def submit(self, command, argument, status):
        if self.closing:
            return
        self.pending_operations += 1
        self.busy = True
        if command == "checkout":
            self.checkout_in_flight = True
        self.set_status(status)
        self.progress.start(12)
        self.progress.grid()
        self.update_controls()
        self.worker.submit(command, argument)

    def refresh_devices(self):
        self.submit("devices", None, "Đang tìm thiết bị ADB đang trực tuyến...")

    def check_environment(self):
        serial = self.current_serial() or None
        self.submit("env_check", serial, "Đang kiểm tra Python, Frida, ADB, Root và ứng dụng Google...")

    def scan(self):
        serial = self.current_serial()
        if not serial:
            self.set_status("Chưa có thiết bị. Hãy bấm Làm mới thiết bị trước.", True)
            return
        payload = {
            "serial": serial,
            "mode": self.mode_var.get(),
            "exclude_invalid_months": self.exclude_15_18_var.get(),
            "extra_skus": self.extra_skus_var.get(),
        }
        self.submit("scan", payload, "Đang kết nối Frida và quét danh sách gói khả dụng...")

    def checkout(self, confirm_ultra=True):
        selected = self.selected_indices()
        if self.pending or self.checkout_in_flight:
            self.set_status("Đang có thanh toán mở. Hãy bấm Kết thúc phiên trước khi mở đơn mới.", True)
            return
        if not selected:
            self.set_status("Hãy chọn ít nhất 1 gói trước khi mở thanh toán.", True)
            return

        selected_offers = [self.offers[i] for i in selected]
        ensure_last = self.ultra_last_var.get()
        ordered_offers = ultra_core.order_for_checkout(selected_offers, ensure_ultra_last=ensure_last)
        ultras = [item for item in ordered_offers if item.get("kind") == "ultra"]

        if ultras and confirm_ultra:
            pro_count = len(ordered_offers) - len(ultras)
            ultra_item = ultras[-1]
            msg = (
                "Xác nhận mở Play Checkout với:\n\n"
                "  • %d Pro Trial miễn phí kỳ đầu\n"
                "  • %s — Giá kỳ đầu: %s\n\n"
                "Công cụ chỉ mở màn hình thanh toán, bạn tự bấm Đăng ký trên giả lập.\n"
                "Lưu ý: Nếu bấm Đăng ký Ultra, không ngắt mạng trong 15 giây xử lý.\n\n"
                "Tiếp tục mở thanh toán?"
                % (pro_count, ultra_item["title"], ultra_item["formatted"])
            )
            if not messagebox.askyesno("Xác nhận mở thanh toán Ultra", msg, parent=self.root):
                return

        offer_keys = [(item["product"], item["offerId"]) for item in ordered_offers]
        self.submit(
            "checkout",
            {"offer_keys": offer_keys, "ensure_ultra_last": ensure_last},
            "Đang mở Play Checkout với %d gói..." % len(offer_keys),
        )

    def finish(self):
        if (self.pending or self.checkout_in_flight) and not messagebox.askyesno(
            "Kết thúc phiên",
            "Bạn đã hoàn tất hoặc hủy thanh toán trên Google Play chưa?",
            parent=self.root,
        ):
            return
        self.submit("finish", None, "Đang ngắt kết nối Frida và kết thúc phiên...")

    def remove_account(self, confirm=True):
        serial = self.current_serial()
        if not serial:
            self.set_status("Chưa có thiết bị. Hãy bấm Làm mới thiết bị trước.", True)
            return
        if self.pending or self.checkout_in_flight:
            self.set_status("Đang có thanh toán mở. Hãy bấm Kết thúc phiên trước khi xóa tài khoản.", True)
            return
        accounts = self.device_accounts_map.get(serial) or []
        if confirm:
            if accounts:
                acct_lines = "\n".join("  • " + email for email in accounts)
                msg = (
                    "Xóa toàn bộ tài khoản Google đang đăng nhập trên thiết bị %s?\n\n%s\n\n"
                    "Thao tác này đăng xuất ngay tài khoản khỏi giả lập và xóa bảng gói hiện tại."
                    % (serial, acct_lines)
                )
            else:
                msg = (
                    "Kiểm tra và xóa tài khoản Google đang đăng nhập trên thiết bị %s?\n\n"
                    "Thao tác này đăng xuất ngay tài khoản khỏi giả lập và xóa bảng gói hiện tại."
                    % serial
                )
            if not messagebox.askyesno("Xóa tài khoản Google", msg, parent=self.root):
                return
        self.submit(
            "remove_account",
            {"serial": serial, "accounts": None},
            "Đang xóa tài khoản Google trên %s..." % serial,
        )

    def select_all(self, selected):
        if not self.check_vars:
            self.set_status("Hãy quét gói trước khi thay đổi lựa chọn.", True)
            return
        for value in self.check_vars:
            value.set(selected)
        self.update_controls()

    def select_pro_only(self):
        if not self.check_vars:
            self.set_status("Hãy quét gói trước khi thay đổi lựa chọn.", True)
            return
        for offer_idx, value in zip(self.check_offer_indices, self.check_vars):
            value.set(self.offers[offer_idx].get("kind") != "ultra")
        self.update_controls()

    def move_ultra_to_bottom(self):
        if not self.row_frames:
            return
        ultra_positions = [
            pos for pos, offer_idx in enumerate(self.check_offer_indices)
            if self.offers[offer_idx].get("kind") == "ultra"
        ]
        if not ultra_positions:
            self.set_status("Không có gói Ultra nào trong danh sách hiện tại.")
            return
        target = len(self.row_frames) - 1
        for pos in reversed(ultra_positions):
            if pos != target:
                self.move_offer(pos, target)
            target -= 1
        self.set_status("Đã đẩy gói Ultra xuống cuối danh sách.")

    def render_offers(self, offers, skipped=None, selected_keys=None, preferred_order=None):
        self.end_drag()
        for child in self.rows.winfo_children():
            child.destroy()
        self.offers = list(offers or [])
        self.skipped = list(skipped or [])
        self.row_frames = []
        self.check_vars = []
        self.check_offer_indices = []
        self.check_buttons = []
        self.product_labels = []

        default_indices = list(range(len(self.offers)))
        if preferred_order is not None:
            by_key = {(self.offers[i]["product"], self.offers[i]["offerId"]): i for i in default_indices}
            ordered_indices = [by_key.pop(key) for key in preferred_order if key in by_key] + list(by_key.values())
        else:
            ordered_indices = default_indices

        wrap = max(200, self.canvas.winfo_width() - 500)
        compact = len(ordered_indices) >= 9
        row_pady = 2 if compact else 5
        for pos, index in enumerate(ordered_indices):
            offer = self.offers[index]
            is_ultra = offer.get("kind") == "ultra"
            identity = (offer["product"], offer["offerId"])
            selected = tk.BooleanVar(value=selected_keys is None or identity in selected_keys)

            frame_style = "Ultra.TFrame" if is_ultra else "Card.TFrame"
            label_style = "Ultra.TLabel" if is_ultra else "Card.TLabel"
            badge_style = "UltraBadge.TLabel" if is_ultra else "ProBadge.TLabel"
            if compact:
                check_style = "CompactUltraOffer.TCheckbutton" if is_ultra else "CompactOffer.TCheckbutton"
            else:
                check_style = "UltraOffer.TCheckbutton" if is_ultra else "Offer.TCheckbutton"

            row_frame = ttk.Frame(self.rows, style=frame_style)
            self.configure_columns(row_frame)
            row_frame.grid(row=pos, column=0, sticky="ew")

            select_cell = ttk.Frame(row_frame, style=frame_style)
            select_cell.grid(row=0, column=0, sticky="w", padx=(8, 4), pady=row_pady)
            grip = ttk.Label(select_cell, text="⋮⋮", style="CardMuted.TLabel" if not is_ultra else "Ultra.TLabel", cursor="fleur")
            grip.pack(side="left", padx=(0, 4))
            button = ttk.Checkbutton(
                select_cell,
                text=str(pos + 1),
                variable=selected,
                command=self.update_controls,
                style=check_style,
            )
            button.pack(side="left")

            kind_label = ttk.Label(
                row_frame,
                text="ULTRA" if is_ultra else "PRO",
                style=badge_style,
                anchor="w",
                cursor="fleur",
            )
            kind_label.grid(row=0, column=1, sticky="ew", padx=10, pady=row_pady)

            dur_text = ultra_core.months_label(offer["months"]) if offer["months"] > 0 else "-"
            period_label = ttk.Label(row_frame, text=dur_text, style=label_style, anchor="w", cursor="fleur")
            period_label.grid(row=0, column=2, sticky="ew", padx=10, pady=row_pady)

            price_text = offer["formatted"] if is_ultra else ("Miễn phí (%s)" % offer["formatted"])
            price_label = ttk.Label(row_frame, text=price_text, style=label_style, anchor="w", cursor="fleur")
            price_label.grid(row=0, column=3, sticky="ew", padx=10, pady=row_pady)

            if compact:
                product_text = "%s — %s" % (offer["product"], offer["offerId"])
                if is_ultra and offer.get("title"):
                    product_text = "%s (%s) — %s" % (offer["product"], offer["title"], offer["offerId"])
            else:
                product_text = offer["product"] + "\n" + offer["offerId"]
                if is_ultra and offer.get("title"):
                    product_text = "%s (%s)\n%s" % (offer["product"], offer["title"], offer["offerId"])
            product_label = ttk.Label(
                row_frame,
                text=product_text,
                style=label_style,
                anchor="w",
                wraplength=wrap,
                cursor="fleur",
            )
            product_label.grid(row=0, column=4, sticky="ew", padx=10, pady=row_pady)

            ttk.Separator(row_frame, style="Row.TSeparator").grid(row=1, column=0, columnspan=5, sticky="ew")
            row_frame._styled = (
                is_ultra,
                compact,
                row_frame,
                select_cell,
                grip,
                button,
                kind_label,
                period_label,
                price_label,
                product_label,
            )
            for draggable in (row_frame, select_cell, grip, kind_label, period_label, price_label, product_label):
                draggable.bind("<ButtonPress-1>", lambda event, f=row_frame: self.start_drag(f, event))
                draggable.bind("<B1-Motion>", self.drag_motion)
                draggable.bind("<ButtonRelease-1>", self.end_drag)
            button.bind("<Alt-Up>", lambda _event, f=row_frame: self._nudge_row(f, -1))
            button.bind("<Alt-Down>", lambda _event, f=row_frame: self._nudge_row(f, 1))

            self.row_frames.append(row_frame)
            self.check_vars.append(selected)
            self.check_offer_indices.append(index)
            self.check_buttons.append(button)
            self.product_labels.append(product_label)

        if self.offers:
            self.empty.place_forget()
        else:
            self.empty.configure(text="Không tìm thấy gói khả dụng\n\nKiểm tra tài khoản Google trên giả lập hoặc đổi chế độ quét.")
            self.empty.place(relx=0.5, rely=0.5, anchor="center")

        self.canvas.yview_moveto(0)
        self.update_controls()
        self._auto_resize_offer_list()

    @staticmethod
    def _set_row_dragging(row_frame, dragging):
        is_ultra, compact, frame, select_cell, grip, button, kind_label, period_label, price_label, product_label = row_frame._styled
        if is_ultra:
            frame_style = "DragUltra.TFrame" if dragging else "Ultra.TFrame"
            label_style = "DragUltra.TLabel" if dragging else "Ultra.TLabel"
            grip_style = "DragUltraMuted.TLabel" if dragging else "Ultra.TLabel"
            badge_style = "DragUltraBadge.TLabel" if dragging else "UltraBadge.TLabel"
            if compact:
                check_style = "CompactDragUltraOffer.TCheckbutton" if dragging else "CompactUltraOffer.TCheckbutton"
            else:
                check_style = "DragUltraOffer.TCheckbutton" if dragging else "UltraOffer.TCheckbutton"
        else:
            frame_style = "Drag.TFrame" if dragging else "Card.TFrame"
            label_style = "Drag.TLabel" if dragging else "Card.TLabel"
            grip_style = "DragMuted.TLabel" if dragging else "CardMuted.TLabel"
            badge_style = "DragProBadge.TLabel" if dragging else "ProBadge.TLabel"
            if compact:
                check_style = "CompactDragOffer.TCheckbutton" if dragging else "CompactOffer.TCheckbutton"
            else:
                check_style = "DragOffer.TCheckbutton" if dragging else "Offer.TCheckbutton"

        frame.configure(style=frame_style)
        select_cell.configure(style=frame_style)
        grip.configure(style=grip_style)
        button.configure(style=check_style)
        kind_label.configure(style=badge_style)
        for label in (period_label, price_label, product_label):
            label.configure(style=label_style)

    def move_offer(self, from_pos, to_pos):
        count = len(self.row_frames)
        if not (0 <= from_pos < count and 0 <= to_pos < count) or from_pos == to_pos:
            return False
        for items in (
            self.row_frames,
            self.check_vars,
            self.check_offer_indices,
            self.check_buttons,
            self.product_labels,
        ):
            items.insert(to_pos, items.pop(from_pos))
        for pos, (frame, button) in enumerate(zip(self.row_frames, self.check_buttons)):
            frame.grid_configure(row=pos)
            button.configure(text=str(pos + 1))
        self.rows.update_idletasks()
        self.update_controls()
        return True

    def _nudge_row(self, row_frame, delta):
        if row_frame in self.row_frames:
            pos = self.row_frames.index(row_frame)
            self.move_offer(pos, pos + delta)
        return "break"

    def start_drag(self, row_frame, _event=None):
        if row_frame not in self.row_frames:
            return
        self.end_drag()
        self.dragged_frame = row_frame
        self._set_row_dragging(row_frame, True)
        self.check_buttons[self.row_frames.index(row_frame)].focus_set()

    def drag_motion(self, event):
        if self.dragged_frame is None or self.dragged_frame not in self.row_frames:
            return
        canvas_top = self.canvas.winfo_rooty()
        canvas_height = self.canvas.winfo_height()
        if canvas_height > 48:
            if event.y_root < canvas_top + 24:
                self.canvas.yview_scroll(-1, "units")
            elif event.y_root > canvas_top + canvas_height - 24:
                self.canvas.yview_scroll(1, "units")
        from_pos = self.row_frames.index(self.dragged_frame)
        to_pos = from_pos
        for i in range(from_pos):
            frame = self.row_frames[i]
            if event.y_root <= frame.winfo_rooty() + frame.winfo_height() / 2:
                to_pos = i
                break
        else:
            for i in range(len(self.row_frames) - 1, from_pos, -1):
                frame = self.row_frames[i]
                if event.y_root >= frame.winfo_rooty() + frame.winfo_height() / 2:
                    to_pos = i
                    break
        if to_pos != from_pos:
            self.move_offer(from_pos, to_pos)

    def end_drag(self, _event=None):
        if self.dragged_frame is not None:
            if self.dragged_frame in self.row_frames:
                self._set_row_dragging(self.dragged_frame, False)
            self.dragged_frame = None

    def _apply_devices(self, raw_devices):
        items = []
        accounts_map = {}
        for entry in raw_devices or []:
            if isinstance(entry, dict):
                serial = entry.get("serial", "")
                label = entry.get("label") or serial
                accounts = list(entry.get("accounts") or ([entry["account"]] if entry.get("account") else []))
            else:
                serial = str(entry)
                label = serial
                accounts = []
            if serial:
                items.append((label, serial))
                accounts_map[serial] = accounts
        self.device_label_to_serial = {label: serial for label, serial in items}
        self.device_accounts_map = accounts_map
        labels = [label for label, _ in items]
        self.device_combo.configure(values=labels)
        current_serial = self.current_serial()
        matched_label = next((label for label, serial in items if serial == current_serial), "")
        if matched_label:
            self.device_display.set(matched_label)
        else:
            self.device_display.set(labels[0] if labels else "")

        silent = self.silent_device_refresh
        self.silent_device_refresh = False
        if silent:
            return
        if items:
            self.set_status("Thiết bị sẵn sàng (%s). Chọn chế độ rồi bấm Quét gói." % self.current_serial())
        else:
            self.set_status("Không thấy thiết bị ADB nào. Hãy mở giả lập và bật ADB rồi bấm Làm mới thiết bị.", True)

    def poll(self):
        for _ in range(200):
            try:
                event, result = self.worker.events.get_nowait()
            except queue.Empty:
                break
            if event == "log":
                self.logs.append(result)
                self.logs = self.logs[-500:]
                if self.log_window is not None and self.log_window.winfo_exists() and self.log_text is not None:
                    self.log_text.configure(state="normal")
                    self.log_text.insert("end", result + "\n")
                    self.log_text.configure(state="disabled")
                    self.log_text.see("end")
                continue
            if event == "closed":
                self.destroy()
                return

            self.pending_operations = max(0, self.pending_operations - 1)
            self.busy = self.pending_operations > 0
            if not self.busy:
                self.progress.stop()
                self.progress.grid_remove()
            if self.closing:
                continue

            if event == "devices":
                self._apply_devices(result)
            elif event == "env_check":
                if result.get("ok"):
                    self.set_status("Môi trường đạt chuẩn (%s — %s)." % (result.get("serial"), result.get("account")))
                else:
                    failed = [c["name"] + ": " + c["detail"] for c in result.get("checks", []) if not c["ok"]]
                    self.set_status("Kiểm tra môi trường lỗi: " + " | ".join(failed[:2]), True)
            elif event == "scan":
                self.active = True
                self.pending = False
                offers = result.get("offers", []) if isinstance(result, dict) else result
                skipped = result.get("skipped", []) if isinstance(result, dict) else []
                self.render_offers(offers, skipped=skipped)
                if offers:
                    self.set_status("Đã tải %d gói. Kiểm tra lựa chọn và thứ tự rồi bấm Mở thanh toán." % len(offers))
                else:
                    self.set_status("Không có gói khả dụng nào cho tài khoản này.", True)
            elif event == "checkout":
                self.checkout_in_flight = False
                self.pending = True
                count = result.get("count", 0) if isinstance(result, dict) else int(result)
                has_ultra = result.get("has_ultra", False) if isinstance(result, dict) else False
                if has_ultra:
                    price = result.get("ultra_price", "?")
                    self.set_status(
                        "Đã mở thanh toán (%d gói, giá Ultra hôm nay: %s). Tự bấm Đăng ký trên giả lập rồi bấm Kết thúc phiên."
                        % (count, price)
                    )
                else:
                    self.set_status(
                        "Đã mở thanh toán (%d Pro Trial, US$0.00). Tự bấm Đăng ký trên giả lập rồi bấm Kết thúc phiên."
                        % count
                    )
            elif event == "finish":
                self.active = False
                self.pending = False
                self.set_status("Đã kết thúc phiên. Danh sách gói vẫn được giữ nguyên trên bảng.")
            elif event == "remove_account":
                self.active = False
                self.pending = False
                self.render_offers([])
                removed = result.get("removed") or [] if isinstance(result, dict) else []
                failed = result.get("failed") or [] if isinstance(result, dict) else []
                remaining = result.get("remaining") or [] if isinstance(result, dict) else []
                if failed:
                    self.set_status(
                        "Không xóa được hết tài khoản (%s). Còn lại: %s"
                        % (", ".join(failed), ", ".join(remaining) or "không có"),
                        True,
                    )
                elif removed:
                    self.set_status("Đã xóa tài khoản Google: %s" % ", ".join(removed))
                else:
                    self.set_status("Không có tài khoản Google nào đang đăng nhập trên thiết bị này.")
                self.silent_device_refresh = True
                self.pending_operations += 1
                self.busy = True
                self.progress.start(12)
                self.progress.grid()
                self.worker.submit("devices", None)
            elif event == "error":
                command, message, pending = result
                self.pending = pending
                if command in ("scan", "finish"):
                    self.active = False
                if command == "checkout":
                    self.checkout_in_flight = False
                    refreshed = self.worker.session.offers
                    if refreshed and refreshed is not self.offers:
                        preferred_order = [
                            (self.offers[index]["product"], self.offers[index]["offerId"])
                            for index in self.check_offer_indices
                        ]
                        selected_keys = {
                            (self.offers[index]["product"], self.offers[index]["offerId"])
                            for index in self.selected_indices()
                        }
                        self.render_offers(
                            refreshed,
                            skipped=self.worker.session.skipped,
                            selected_keys=selected_keys,
                            preferred_order=preferred_order,
                        )
                    message += " Đã cập nhật lại danh sách gói; vui lòng kiểm tra và thử lại."
                display = message if len(message) <= 300 else message[:260] + "... Xem chi tiết trong Nhật ký."
                self.set_status(display or "Thao tác thất bại. Mở Xem nhật ký để xem chi tiết.", True)
                self.logs.append("[ERROR] " + message)

            self.update_controls()
            if self.close_requested and not self.checkout_in_flight:
                self.close_requested = False
                self.close()

        self.poll_id = self.root.after(80, self.poll)

    def destroy(self):
        self.progress.stop()
        for timer in (self.poll_id, self.refresh_id, self.donate_id):
            if timer is not None:
                self.root.after_cancel(timer)
        self.root.destroy()

    @staticmethod
    def _should_show_donate_on_start():
        if not DONATE_PREFS_PATH.is_file():
            return True
        try:
            data = json.loads(DONATE_PREFS_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return True
        return not bool(data.get("hide_on_start", False))

    @staticmethod
    def _save_donate_pref(hide_on_start):
        try:
            DONATE_PREFS_PATH.write_text(
                json.dumps({"hide_on_start": bool(hide_on_start)}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass

    def show_donate(self):
        if self.donate_window is not None and self.donate_window.winfo_exists():
            self.donate_window.deiconify()
            self.donate_window.lift()
            self.donate_window.focus_set()
            return

        win = tk.Toplevel(self.root)
        self.donate_window = win
        win.title("Ủng hộ tác giả — Donate")
        win.configure(background="white")
        win.resizable(False, False)
        win.transient(self.root)

        panel = ttk.Frame(win, style="Card.TFrame", padding=(18, 16))
        panel.pack(fill="both", expand=True)

        ttk.Label(
            panel,
            text="Ủng hộ tác giả (Donate)",
            style="Section.TLabel",
            font=("Segoe UI", 14, "bold"),
        ).pack(anchor="w")
        ttk.Label(
            panel,
            text="Nếu công cụ hữu ích, bạn có thể quét mã QR TPBank bên dưới để mời tác giả một ly cà phê.",
            style="CardMuted.TLabel",
        ).pack(anchor="w", pady=(3, 12))

        if DONATE_IMAGE_PATH.is_file():
            try:
                self.donate_image = tk.PhotoImage(file=str(DONATE_IMAGE_PATH))
                img_frame = tk.Frame(panel, background="#e2e7f0", padx=1, pady=1)
                img_frame.pack(pady=(0, 12))
                tk.Label(img_frame, image=self.donate_image, background="white", borderwidth=0).pack()
            except tk.TclError:
                self.donate_image = None
        if self.donate_image is None:
            ttk.Label(
                panel,
                text="Không tải được ảnh QR tại %s\nNgân hàng: %s — %s — STK: %s"
                % (DONATE_IMAGE_PATH.name, DONATE_BANK, DONATE_ACCOUNT_NAME, DONATE_ACCOUNT_NUMBER),
                style="Card.TLabel",
                justify="center",
            ).pack(pady=(8, 12))

        info_text = "%s   |   %s   |   STK: %s" % (DONATE_BANK, DONATE_ACCOUNT_NAME, DONATE_ACCOUNT_NUMBER)
        ttk.Label(
            panel,
            text=info_text,
            style="Card.TLabel",
            font=("Segoe UI", 10, "bold"),
        ).pack(anchor="w")
        ttk.Label(
            panel,
            text=SUPPORT_CONTACT,
            style="CardMuted.TLabel",
        ).pack(anchor="w", pady=(2, 0))

        self.donate_status = tk.StringVar(master=win, value="")
        ttk.Label(panel, textvariable=self.donate_status, style="ProBadge.TLabel").pack(anchor="w", pady=(2, 8))

        self.donate_hide_var = tk.BooleanVar(master=win, value=not self._should_show_donate_on_start())
        ttk.Checkbutton(
            panel,
            text="Không tự hiện lại khi mở ứng dụng",
            variable=self.donate_hide_var,
            command=lambda: self._save_donate_pref(self.donate_hide_var.get()),
        ).pack(anchor="w", pady=(0, 10))

        btns = ttk.Frame(panel, style="Card.TFrame")
        btns.pack(fill="x")
        ttk.Button(btns, text="Sao chép STK", command=self._copy_donate_account).pack(side="left")
        ttk.Button(btns, text="Đóng", style="Primary.TButton", command=self._close_donate).pack(side="right")

        win.protocol("WM_DELETE_WINDOW", self._close_donate)
        win.bind("<Escape>", lambda _event: self._close_donate())
        win.update_idletasks()

        w = win.winfo_reqwidth()
        h = win.winfo_reqheight()
        sw = win.winfo_screenwidth()
        sh = win.winfo_screenheight()
        if self.root.winfo_viewable():
            rx = self.root.winfo_rootx() + (self.root.winfo_width() - w) // 2
            ry = self.root.winfo_rooty() + (self.root.winfo_height() - h) // 2
        else:
            rx = (sw - w) // 2
            ry = (sh - h) // 2
        rx = max(0, min(rx, max(0, sw - w)))
        ry = max(0, min(ry, max(0, sh - h - 40)))
        win.geometry("+%d+%d" % (rx, ry))

    def _copy_donate_account(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(DONATE_ACCOUNT_RAW)
        if self.donate_status is not None:
            self.donate_status.set("Đã sao chép STK %s (%s)." % (DONATE_ACCOUNT_NUMBER, DONATE_BANK))

    def _close_donate(self):
        if self.donate_hide_var is not None:
            self._save_donate_pref(self.donate_hide_var.get())
        if self.donate_window is not None and self.donate_window.winfo_exists():
            self.donate_window.destroy()
        self.donate_window = None

    def show_log(self):
        if self.log_window is not None and self.log_window.winfo_exists():
            self.log_window.lift()
            return
        self.log_window = tk.Toplevel(self.root)
        self.log_window.title("Nhật ký phiên làm việc")
        self.log_window.geometry("840x440")
        frame = ttk.Frame(self.log_window, padding=10)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)

        self.log_text = tk.Text(
            frame,
            wrap="word",
            background="white",
            foreground=self.INK,
            font=("Consolas", 10),
            padx=10,
            pady=10,
        )
        self.log_text.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.log_text.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=scroll.set)
        self.log_text.insert("end", "\n".join(self.logs) + ("\n" if self.logs else ""))
        self.log_text.configure(state="disabled")
        self.log_text.see("end")

        btns = ttk.Frame(frame)
        btns.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        ttk.Button(btns, text="Sao chép", command=self._copy_logs).pack(side="left", padx=(0, 8))
        ttk.Button(btns, text="Xóa nhật ký", command=self._clear_logs).pack(side="left")

    def _copy_logs(self):
        self.root.clipboard_clear()
        self.root.clipboard_append("\n".join(self.logs))

    def _clear_logs(self):
        self.logs.clear()
        if self.log_text is not None and self.log_window is not None and self.log_window.winfo_exists():
            self.log_text.configure(state="normal")
            self.log_text.delete("1.0", "end")
            self.log_text.configure(state="disabled")

    def close(self):
        if self.closing:
            return
        if self.checkout_in_flight:
            self.close_requested = True
            self.set_status("Đang mở màn hình thanh toán. Hộp thoại đóng sẽ hiện sau khi hoàn tất.")
            return
        if self.pending and not messagebox.askyesno(
            "Đóng trình quản lý",
            "Đóng cửa sổ và ngắt kết nối giả lập? Hãy hoàn tất hoặc hủy thanh toán trên Google Play trước.",
            parent=self.root,
        ):
            return
        self.closing = True
        self.set_status("Đang đóng phiên và giải phóng kết nối Frida...")
        self.update_controls()
        self.worker.submit("close")


def main():
    root = tk.Tk()
    UltraManager(root)
    root.mainloop()


if __name__ == "__main__":
    main()
