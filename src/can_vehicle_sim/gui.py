from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from can_vehicle_sim.bus_load import LoadTargetRegistry
from can_vehicle_sim.can_bitrate import (
    AUTO_DETECT_LABEL,
    CUSTOM_LABEL,
    PROBE_DETECT_HINT,
    BitrateDetectResult,
    combobox_values,
    detect_bitrate,
    label_for_bitrate,
    parse_bitrate_label,
)
from can_vehicle_sim.config import load_config
from can_vehicle_sim.kvaser_detect import KvaserChannel, detect_kvaser_channels
from can_vehicle_sim.simulator import SimulatorStatus, VehicleCanSimulator, _agent_debug_log


SCENARIOS = ("idle", "urban", "motorway", "stop_start", "fault_demo")
DISABLED_DEVICE_LABEL = "— Disabled —"


class SimulatorGui(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("CAN Vehicle Simulator")
        self.geometry("680x720")
        self.minsize(520, 480)
        self.resizable(True, True)

        self.config_data = load_config()
        self.simulator = VehicleCanSimulator(self.config_data)
        can1 = self.config_data.can.network("CAN1")
        can2 = self.config_data.can.network("CAN2")
        # #region agent log
        _agent_debug_log(
            "src/can_vehicle_sim/gui.py:26",
            "gui initialized from source",
            {
                "can1_channel": can1.channel,
                "can2_channel": can2.channel,
                "can2_fd": can2.fd,
                "can2_bitrate": can2.bitrate,
            },
            "F,H",
        )
        # #endregion
        self.status_queue: queue.Queue[SimulatorStatus | str] = queue.Queue()
        self.detect_queue: queue.Queue[tuple[list[KvaserChannel], str]] = queue.Queue()
        self.bitrate_detect_queue: queue.Queue[tuple[str, BitrateDetectResult]] = queue.Queue()
        self.stop_event: threading.Event | None = None
        self.worker: threading.Thread | None = None
        self.bitrate_detect_worker: threading.Thread | None = None
        self.detected_channels: list[KvaserChannel] = []
        self._devices_ready = False
        self._detected_bitrate_bps: dict[str, int | None] = {"can1": None, "can2": None}

        self.can1_channel_var = tk.StringVar(value=str(can1.channel))
        self.can2_channel_var = tk.StringVar(value=str(can2.channel))
        self.scenario_var = tk.StringVar(value=self.config_data.simulation.scenario)
        self.dry_run_var = tk.BooleanVar(value=self.config_data.simulation.dry_run)
        self.can2_demo_var = tk.BooleanVar(value=False)
        self.can1_device_var = tk.StringVar(value="Checking for Kvaser hardware...")
        self.can2_device_var = tk.StringVar(value="Checking for Kvaser hardware...")
        self.state_var = tk.StringVar(value="Stopped")
        self.can1_counter_var = tk.StringVar(value="0")
        self.can1_health_var = tk.StringVar(value="")
        self.can2_state_var = tk.StringVar(value="Stopped")
        self.can2_counter_var = tk.StringVar(value="0")
        self.can2_health_var = tk.StringVar(value="")
        self.speed_var = tk.StringVar(value="0.0 km/h")
        self.rpm_var = tk.StringVar(value="0 rpm")
        self.can1_bus_load_var = tk.DoubleVar(value=0.0)
        self.can2_bus_load_var = tk.DoubleVar(value=0.0)
        self.can1_bus_load_text_var = tk.StringVar(value="0 %")
        self.can2_bus_load_text_var = tk.StringVar(value="0 %")
        self.can1_load_target_var = tk.IntVar(value=0)
        self.can2_load_target_var = tk.IntVar(value=0)
        self.load_targets = LoadTargetRegistry()
        self.error_var = tk.StringVar(value="")

        self._build()
        self._sync_load_targets()
        self.can1_load_target_var.trace_add("write", self._on_load_target_changed)
        self.can2_load_target_var.trace_add("write", self._on_load_target_changed)
        self._configure_bus_load_styles()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._refresh_devices()
        self.after(250, self._drain_status_queue)
        self.after(250, self._drain_detect_queue)
        self.after(250, self._drain_bitrate_detect_queue)

    def _build(self) -> None:
        content = self._create_scrollable_content()
        padding = {"padx": 12, "pady": 6}

        settings = ttk.LabelFrame(content, text="CAN Output")
        settings.pack(fill="x", padx=12, pady=10)

        ttk.Label(settings, text="CAN1 Kvaser device").grid(row=0, column=0, sticky="w", **padding)
        self.can1_device_box = ttk.Combobox(
            settings,
            textvariable=self.can1_device_var,
            values=(),
            width=44,
            state="readonly",
        )
        self.can1_device_box.grid(row=0, column=1, sticky="w", **padding)
        self.can1_device_box.bind("<<ComboboxSelected>>", self._on_can1_device_selected)
        self.refresh_button = ttk.Button(settings, text="Refresh", command=self._refresh_devices)
        self.refresh_button.grid(row=0, column=2, sticky="w", **padding)

        self._build_bitrate_row(
            settings,
            row=1,
            label="CAN1 bitrate",
            initial_bps=self.config_data.can.network("CAN1").bitrate,
            network="can1",
            padding=padding,
        )

        ttk.Label(settings, text="CAN2 Kvaser device").grid(row=2, column=0, sticky="w", **padding)
        self.can2_device_box = ttk.Combobox(
            settings,
            textvariable=self.can2_device_var,
            values=(),
            width=44,
            state="readonly",
        )
        self.can2_device_box.grid(row=2, column=1, sticky="w", **padding)
        self.can2_device_box.bind("<<ComboboxSelected>>", self._on_can2_device_selected)

        self._build_bitrate_row(
            settings,
            row=3,
            label="CAN2 bitrate",
            initial_bps=self.config_data.can.network("CAN2").bitrate,
            network="can2",
            padding=padding,
        )

        ttk.Label(settings, text="Scenario").grid(row=4, column=0, sticky="w", **padding)
        scenario_box = ttk.Combobox(
            settings,
            textvariable=self.scenario_var,
            values=SCENARIOS,
            width=18,
            state="readonly",
        )
        scenario_box.grid(row=4, column=1, sticky="w", **padding)

        ttk.Label(settings, text="CAN1 target load %").grid(row=5, column=0, sticky="w", **padding)
        can1_target = ttk.Spinbox(
            settings,
            from_=0,
            to=100,
            textvariable=self.can1_load_target_var,
            width=10,
        )
        can1_target.grid(row=5, column=1, sticky="w", **padding)
        ttk.Label(settings, text="0 = normal DBC traffic").grid(row=5, column=2, sticky="w", **padding)

        ttk.Label(settings, text="CAN2 target load %").grid(row=6, column=0, sticky="w", **padding)
        can2_target = ttk.Spinbox(
            settings,
            from_=0,
            to=100,
            textvariable=self.can2_load_target_var,
            width=10,
        )
        can2_target.grid(row=6, column=1, sticky="w", **padding)
        ttk.Label(settings, text="0 = normal DBC traffic only").grid(row=6, column=2, sticky="w", **padding)

        ttk.Checkbutton(
            settings,
            text="Dry-run, do not transmit to CAN hardware",
            variable=self.dry_run_var,
        ).grid(row=7, column=0, columnspan=3, sticky="w", **padding)

        ttk.Checkbutton(
            settings,
            text="CAN2 demo/silent, encode but do not transmit CAN2",
            variable=self.can2_demo_var,
        ).grid(row=8, column=0, columnspan=3, sticky="w", **padding)

        controls = ttk.Frame(content)
        controls.pack(fill="x", padx=12, pady=4)
        self.start_button = ttk.Button(controls, text="Start", command=self._start, state="disabled")
        self.start_button.pack(side="left", padx=(0, 8))
        self.stop_button = ttk.Button(controls, text="Stop", command=self._stop, state="disabled")
        self.stop_button.pack(side="left")
        ttk.Button(controls, text="Export DBC", command=self._export_dbc).pack(side="left", padx=(16, 0))

        status = ttk.LabelFrame(content, text="Lightweight Status")
        status.pack(fill="x", padx=12, pady=10)
        status.columnconfigure(1, weight=1)
        status.columnconfigure(3, weight=1)

        ttk.Label(status, text="CAN1").grid(row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(6, 2))
        ttk.Label(status, text="CAN2").grid(row=0, column=2, columnspan=2, sticky="w", padx=12, pady=(6, 2))
        self._status_row(status, 1, "State", self.state_var, column=0)
        self._status_row(status, 2, "Messages sent", self.can1_counter_var, column=0)
        self._status_row(status, 3, "Health", self.can1_health_var, column=0, selectable=True)
        self._status_row(status, 4, "Vehicle speed", self.speed_var, column=0)
        self._status_row(status, 1, "State", self.can2_state_var, column=2)
        self._status_row(status, 2, "Messages sent", self.can2_counter_var, column=2)
        self._status_row(status, 3, "Health", self.can2_health_var, column=2, selectable=True)
        self._status_row(status, 4, "Engine speed", self.rpm_var, column=2)
        self.can1_bus_load_bar = self._bus_load_column(
            status,
            row=5,
            column=0,
            load_var=self.can1_bus_load_var,
            text_var=self.can1_bus_load_text_var,
        )
        self.can2_bus_load_bar = self._bus_load_column(
            status,
            row=5,
            column=2,
            load_var=self.can2_bus_load_var,
            text_var=self.can2_bus_load_text_var,
        )
        self._status_multiline_row(status, 6, "Last error", self.error_var, column=0, columnspan=3)

        note = ttk.Label(
            content,
            text=(
                "Target load % regulates each bus toward your value (watch the bars). "
                "DBC vehicle frames always transmit; 0x7FE filler frames top up the remainder. "
                "Set to 0 for natural DBC traffic only."
            ),
            wraplength=620,
        )
        note.pack(fill="x", padx=12, pady=(4, 10))
        self._bind_scroll_wheel(content, self._scroll_canvas)

    def _create_scrollable_content(self) -> ttk.Frame:
        outer = ttk.Frame(self)
        outer.pack(fill="both", expand=True)

        canvas = tk.Canvas(outer, highlightthickness=0)
        v_scroll = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        h_scroll = ttk.Scrollbar(outer, orient="horizontal", command=canvas.xview)
        content = ttk.Frame(canvas)
        canvas.create_window((0, 0), window=content, anchor="nw")
        self._scroll_canvas = canvas

        def _update_scroll_region(_event: object | None = None) -> None:
            canvas.update_idletasks()
            canvas.configure(scrollregion=canvas.bbox("all"))

        content.bind("<Configure>", _update_scroll_region)
        canvas.configure(yscrollcommand=v_scroll.set, xscrollcommand=h_scroll.set)

        v_scroll.pack(side="right", fill="y")
        h_scroll.pack(side="bottom", fill="x")
        canvas.pack(side="left", fill="both", expand=True)

        return content

    def _build_bitrate_row(
        self,
        parent: ttk.LabelFrame,
        *,
        row: int,
        label: str,
        initial_bps: int,
        network: str,
        padding: dict[str, int],
    ) -> None:
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="nw", **padding)

        preset = label_for_bitrate(initial_bps)
        mode_var = tk.StringVar(value=preset or CUSTOM_LABEL)
        custom_var = tk.StringVar(value=str(initial_bps))
        status_var = tk.StringVar()

        controls = ttk.Frame(parent)
        controls.grid(row=row, column=1, sticky="w", **padding)

        box = ttk.Combobox(
            controls,
            textvariable=mode_var,
            values=combobox_values(),
            width=26,
            state="readonly",
        )
        box.pack(side="left")
        box.bind("<<ComboboxSelected>>", lambda _event, net=network: self._on_bitrate_mode_changed(net))

        custom_entry = ttk.Entry(controls, textvariable=custom_var, width=10)
        detect_button = ttk.Button(
            controls,
            text="Detect",
            command=lambda net=network: self._start_bitrate_detect(net),
        )

        ttk.Label(parent, textvariable=status_var, wraplength=220).grid(
            row=row,
            column=2,
            sticky="w",
            **padding,
        )

        setattr(self, f"_{network}_bitrate_mode_var", mode_var)
        setattr(self, f"_{network}_bitrate_custom_var", custom_var)
        setattr(self, f"_{network}_bitrate_status_var", status_var)
        setattr(self, f"_{network}_bitrate_custom_entry", custom_entry)
        setattr(self, f"_{network}_bitrate_detect_button", detect_button)
        setattr(self, f"_{network}_bitrate_box", box)

        self._on_bitrate_mode_changed(network)

    def _on_bitrate_mode_changed(self, network: str) -> None:
        mode_var: tk.StringVar = getattr(self, f"_{network}_bitrate_mode_var")
        custom_entry: ttk.Entry = getattr(self, f"_{network}_bitrate_custom_entry")
        detect_button: ttk.Button = getattr(self, f"_{network}_bitrate_detect_button")
        status_var: tk.StringVar = getattr(self, f"_{network}_bitrate_status_var")
        mode = mode_var.get()

        custom_entry.pack_forget()
        detect_button.pack_forget()

        if mode == CUSTOM_LABEL:
            custom_entry.pack(side="left", padx=(6, 0))
        elif mode == AUTO_DETECT_LABEL:
            detect_button.pack(side="left", padx=(6, 0))
            status_var.set(
                "Autodetect sends test frames at each standard bitrate and picks the cleanest. "
                "Connect your datalogger on the bus. Click Detect to run, or pick a preset (e.g. 250 kbit/s)."
            )
        else:
            status_var.set("")

    def _start_bitrate_detect(self, network: str) -> None:
        if self.bitrate_detect_worker and self.bitrate_detect_worker.is_alive():
            return
        channel_var = self.can1_channel_var if network == "can1" else self.can2_channel_var
        try:
            channel = int(channel_var.get())
        except ValueError:
            messagebox.showerror("Invalid channel", f"Set a numeric channel before autodetect on {network.upper()}.")
            return

        status_var: tk.StringVar = getattr(self, f"_{network}_bitrate_status_var")
        detect_button: ttk.Button = getattr(self, f"_{network}_bitrate_detect_button")
        box: ttk.Combobox = getattr(self, f"_{network}_bitrate_box")

        status_var.set(f"Probing bitrates on channel {channel} (sends test frames)…")
        detect_button.configure(state="disabled")
        box.configure(state="disabled")
        self.bitrate_detect_worker = threading.Thread(
            target=self._bitrate_detect_worker,
            args=(network, channel),
            daemon=True,
        )
        self.bitrate_detect_worker.start()

    def _bitrate_detect_worker(self, network: str, channel: int) -> None:
        result = detect_bitrate(channel)
        self.bitrate_detect_queue.put((network, result))

    def _drain_bitrate_detect_queue(self) -> None:
        try:
            while True:
                network, result = self.bitrate_detect_queue.get_nowait()
                self._apply_bitrate_detect_result(network, result)
        except queue.Empty:
            pass
        self.after(250, self._drain_bitrate_detect_queue)

    def _apply_bitrate_detect_result(self, network: str, result: BitrateDetectResult) -> None:
        mode_var: tk.StringVar = getattr(self, f"_{network}_bitrate_mode_var")
        custom_var: tk.StringVar = getattr(self, f"_{network}_bitrate_custom_var")
        status_var: tk.StringVar = getattr(self, f"_{network}_bitrate_status_var")
        detect_button: ttk.Button = getattr(self, f"_{network}_bitrate_detect_button")
        box: ttk.Combobox = getattr(self, f"_{network}_bitrate_box")

        detect_button.configure(state="normal")
        box.configure(state="readonly")

        if result.bitrate is not None:
            self._detected_bitrate_bps[network] = result.bitrate
            preset = label_for_bitrate(result.bitrate)
            if preset:
                mode_var.set(preset)
                self._on_bitrate_mode_changed(network)
            else:
                mode_var.set(CUSTOM_LABEL)
                custom_var.set(str(result.bitrate))
                self._on_bitrate_mode_changed(network)
            status_var.set(result.message)
            messagebox.showinfo(
                f"{network.upper()} bitrate detected",
                result.message,
            )
            return

        self._detected_bitrate_bps[network] = None
        status_var.set(result.message)
        if result.bitrate is None:
            messagebox.showinfo(
                f"{network.upper()} autodetect",
                result.message,
            )

    def _resolve_bitrate_bps(self, network: str) -> int:
        mode_var: tk.StringVar = getattr(self, f"_{network}_bitrate_mode_var")
        custom_var: tk.StringVar = getattr(self, f"_{network}_bitrate_custom_var")
        mode = mode_var.get()

        if mode == AUTO_DETECT_LABEL:
            detected = self._detected_bitrate_bps.get(network)
            if detected is None:
                raise ValueError(
                    f"{network.upper()} is set to Auto-detect but no bitrate was found. "
                    f"{PROBE_DETECT_HINT}"
                )
            return detected

        if mode == CUSTOM_LABEL:
            return int(custom_var.get().strip())

        parsed = parse_bitrate_label(mode)
        if parsed is None:
            raise ValueError(f"{network.upper()} bitrate setting is not valid.")
        return parsed

    def _bind_scroll_wheel(self, widget: tk.Misc, canvas: tk.Canvas) -> None:
        def _scroll_vertical(event: tk.Event) -> None:
            if event.delta:
                canvas.yview_scroll(int(-event.delta / 120), "units")
            elif event.num == 4:
                canvas.yview_scroll(-1, "units")
            elif event.num == 5:
                canvas.yview_scroll(1, "units")

        def _scroll_horizontal(event: tk.Event) -> None:
            if event.delta:
                canvas.xview_scroll(int(-event.delta / 120), "units")
            elif event.num == 4:
                canvas.xview_scroll(-1, "units")
            elif event.num == 5:
                canvas.xview_scroll(1, "units")

        widget.bind("<MouseWheel>", _scroll_vertical)
        widget.bind("<Shift-MouseWheel>", _scroll_horizontal)
        widget.bind("<Button-4>", _scroll_vertical)
        widget.bind("<Button-5>", _scroll_vertical)
        for child in widget.winfo_children():
            self._bind_scroll_wheel(child, canvas)

    def _status_row(
        self,
        parent: ttk.Frame,
        row: int,
        label: str,
        variable: tk.StringVar,
        *,
        column: int,
        columnspan: int = 1,
        selectable: bool = False,
    ) -> None:
        ttk.Label(parent, text=label).grid(row=row, column=column, sticky="w", padx=12, pady=5)
        if selectable:
            width = 52 if columnspan > 1 else 28
            value_widget = ttk.Entry(
                parent,
                textvariable=variable,
                state="readonly",
                width=width,
            )
            value_widget.grid(
                row=row,
                column=column + 1,
                columnspan=columnspan,
                sticky="ew",
                padx=12,
                pady=5,
            )
            return
        value_label = ttk.Label(parent, textvariable=variable)
        value_label.grid(row=row, column=column + 1, columnspan=columnspan, sticky="w", padx=12, pady=5)

    def _status_multiline_row(
        self,
        parent: ttk.Frame,
        row: int,
        label: str,
        variable: tk.StringVar,
        *,
        column: int,
        columnspan: int = 1,
    ) -> None:
        ttk.Label(parent, text=label).grid(row=row, column=column, sticky="nw", padx=12, pady=5)
        text = tk.Text(parent, height=4, wrap="word", relief="solid", borderwidth=1)
        text.grid(
            row=row,
            column=column + 1,
            columnspan=columnspan,
            sticky="ew",
            padx=12,
            pady=5,
        )
        self._bind_readonly_text(text)
        variable.trace_add("write", lambda *_args: self._sync_text_from_var(text, variable))
        self._sync_text_from_var(text, variable)

    @staticmethod
    def _sync_text_from_var(text: tk.Text, variable: tk.StringVar) -> None:
        value = variable.get()
        if text.get("1.0", "end-1c") == value:
            return
        text.delete("1.0", "end")
        if value:
            text.insert("1.0", value)

    @staticmethod
    def _bind_readonly_text(text: tk.Text) -> None:
        def on_key(event: tk.Event) -> str | None:
            if event.state & 0x4 and event.keysym.lower() in ("c", "a", "insert"):
                return None
            if event.keysym in (
                "Left",
                "Right",
                "Up",
                "Down",
                "Home",
                "End",
                "Prior",
                "Next",
                "Shift_L",
                "Shift_R",
            ):
                return None
            return "break"

        text.bind("<Key>", on_key)
        for sequence in ("<<Cut>>", "<<Paste>>", "<<Clear>>"):
            text.bind(sequence, lambda _event: "break")

    def _configure_bus_load_styles(self) -> None:
        style = ttk.Style(self)
        style.configure("CanLoad.low.Horizontal.TProgressbar", troughcolor="#e8e8e8", background="#2e7d32")
        style.configure("CanLoad.mid.Horizontal.TProgressbar", troughcolor="#e8e8e8", background="#f9a825")
        style.configure("CanLoad.high.Horizontal.TProgressbar", troughcolor="#e8e8e8", background="#c62828")

    def _bus_load_style(self, percent: float) -> str:
        if percent >= 75.0:
            return "CanLoad.high.Horizontal.TProgressbar"
        if percent >= 40.0:
            return "CanLoad.mid.Horizontal.TProgressbar"
        return "CanLoad.low.Horizontal.TProgressbar"

    def _bus_load_column(
        self,
        parent: ttk.Frame,
        *,
        row: int,
        column: int,
        load_var: tk.DoubleVar,
        text_var: tk.StringVar,
    ) -> ttk.Progressbar:
        ttk.Label(parent, text="Bus load").grid(
            row=row,
            column=column,
            sticky="w",
            padx=12,
            pady=(8, 2),
        )
        bar_frame = ttk.Frame(parent)
        bar_frame.grid(row=row, column=column + 1, sticky="ew", padx=12, pady=(8, 5))
        bar = ttk.Progressbar(
            bar_frame,
            variable=load_var,
            maximum=100.0,
            length=195,
            mode="determinate",
            style="CanLoad.low.Horizontal.TProgressbar",
        )
        bar.pack(side="left", fill="x", expand=True)
        ttk.Label(bar_frame, textvariable=text_var, width=7).pack(side="left", padx=(6, 0))
        return bar

    def _update_bus_load_bar(self, bar: ttk.Progressbar, percent: float) -> None:
        clamped = max(0.0, min(100.0, percent))
        bar.configure(style=self._bus_load_style(clamped))

    def _refresh_devices(self) -> None:
        self._devices_ready = False
        self.start_button.configure(state="disabled")
        self.can1_device_var.set("Checking for Kvaser hardware...")
        self.can2_device_var.set("Checking for Kvaser hardware...")
        self.refresh_button.configure(state="disabled")
        threading.Thread(target=self._detect_worker, daemon=True).start()

    def _detect_worker(self) -> None:
        result = detect_kvaser_channels()
        channels, message = result
        # #region agent log
        _agent_debug_log(
            "src/can_vehicle_sim/gui.py:183",
            "kvaser detection completed",
            {
                "message": message,
                "channels": [
                    {
                        "channel": channel.channel,
                        "device_name": channel.device_name,
                        "serial": channel.serial,
                        "is_virtual": channel.is_virtual,
                    }
                    for channel in channels
                ],
            },
            "F,H",
        )
        # #endregion
        self.detect_queue.put(result)

    def _drain_detect_queue(self) -> None:
        try:
            channels, message = self.detect_queue.get_nowait()
        except queue.Empty:
            self.after(250, self._drain_detect_queue)
            return

        self.detected_channels = channels
        labels = [channel.label for channel in channels]
        self.can1_device_box.configure(values=labels)
        self.can2_device_box.configure(values=[DISABLED_DEVICE_LABEL] + labels)
        self.refresh_button.configure(state="normal")

        if channels:
            self._assign_detected_channels(channels)
            self._devices_ready = True
            mode = "dry-run left on for virtual channel" if self._selected_channel_is_virtual() else "ready to transmit"
            self.error_var.set(f"{message}; {mode}")
            if not self._selected_channel_is_virtual():
                self.start_button.configure(state="normal")
        else:
            self.can1_device_var.set(message)
            self.can2_device_var.set(message)
            self.dry_run_var.set(True)
            self.error_var.set(message)
            self._devices_ready = False

        self.after(250, self._drain_detect_queue)

    def _on_can1_device_selected(self, _event: object | None = None) -> None:
        selected_label = self.can1_device_var.get()
        for channel in self.detected_channels:
            if channel.label == selected_label:
                self.can1_channel_var.set(str(channel.channel))
                self.dry_run_var.set(self._selected_channel_is_virtual())
                self._update_start_button_state()
                return

    def _on_can2_device_selected(self, _event: object | None = None) -> None:
        selected_label = self.can2_device_var.get()
        if selected_label == DISABLED_DEVICE_LABEL:
            self.can2_demo_var.set(True)
            self._update_start_button_state()
            return
        for channel in self.detected_channels:
            if channel.label == selected_label:
                self.can2_channel_var.set(str(channel.channel))
                self.can2_demo_var.set(False)
                self.dry_run_var.set(self._selected_channel_is_virtual())
                self._update_start_button_state()
                return

    def _update_start_button_state(self) -> None:
        if self.worker and self.worker.is_alive():
            return
        if not self._devices_ready:
            self.start_button.configure(state="disabled")
            return
        if self.dry_run_var.get() or not self._selected_channel_is_virtual():
            self.start_button.configure(state="normal")
        else:
            self.start_button.configure(state="disabled")

    def _assign_detected_channels(self, channels: list[KvaserChannel]) -> None:
        physical = [channel for channel in channels if not channel.is_virtual]
        can2 = next((channel for channel in physical if "u100" in channel.device_name.lower()), None)
        if can2 is None:
            can2 = physical[1] if len(physical) > 1 else channels[min(1, len(channels) - 1)]
        can1 = next((channel for channel in physical if channel.channel != can2.channel), channels[0])

        self.can1_device_var.set(can1.label)
        self.can2_device_var.set(can2.label)
        self.can1_channel_var.set(str(can1.channel))
        self.can2_channel_var.set(str(can2.channel))
        self.dry_run_var.set(can1.is_virtual or can2.is_virtual)
        self._update_start_button_state()

    def _selected_channel_is_virtual(self) -> bool:
        selected_labels = {self.can1_device_var.get(), self.can2_device_var.get()}
        return any(channel.is_virtual for channel in self.detected_channels if channel.label in selected_labels)

    def _on_load_target_changed(self, *_args: str) -> None:
        self._sync_load_targets()

    def _sync_load_targets(self) -> None:
        self.load_targets.set("CAN1", self._read_load_target(self.can1_load_target_var))
        self.load_targets.set("CAN2", self._read_load_target(self.can2_load_target_var))

    @staticmethod
    def _read_load_target(variable: tk.IntVar) -> float:
        try:
            return float(variable.get())
        except tk.TclError:
            return 0.0

    def _start(self) -> None:
        if self.worker and self.worker.is_alive():
            return

        if not self._devices_ready:
            messagebox.showwarning(
                "Hardware not ready",
                "Wait for Kvaser detection to finish (use Refresh if it stalled).",
            )
            return

        _can2_disabled = self.can2_device_var.get() == DISABLED_DEVICE_LABEL
        try:
            can1_channel = int(self.can1_channel_var.get())
            can1_bitrate = self._resolve_bitrate_bps("can1")
            if _can2_disabled:
                can2_channel = self.config_data.can.network("CAN2").channel
                can2_bitrate = self.config_data.can.network("CAN2").bitrate
            else:
                can2_channel = int(self.can2_channel_var.get())
                can2_bitrate = self._resolve_bitrate_bps("can2")
        except ValueError as exc:
            messagebox.showerror("Invalid settings", str(exc))
            return

        if not self.dry_run_var.get() and not self.can2_demo_var.get() and can1_channel == can2_channel:
            messagebox.showerror(
                "Invalid settings",
                f"CAN1 and CAN2 both use Kvaser channel {can1_channel}. "
                "Each network needs its own adapter channel.",
            )
            return

        if self.can2_demo_var.get() and not _can2_disabled:
            if not messagebox.askyesno(
                "CAN2 demo mode",
                "CAN2 demo/silent is enabled: CAN2 frames are encoded but not transmitted. Continue?",
            ):
                return

        self._sync_load_targets()
        for name, target in (("CAN1", self.load_targets.get("CAN1")), ("CAN2", self.load_targets.get("CAN2"))):
            if target < 0 or target > 100:
                messagebox.showerror("Invalid settings", f"{name} target load must be between 0 and 100.")
                return

        self.stop_event = threading.Event()
        self.worker = threading.Thread(
            target=self._run_worker,
            kwargs={
                "can1_channel": can1_channel,
                "can1_bitrate": can1_bitrate,
                "can2_channel": can2_channel,
                "can2_bitrate": can2_bitrate,
                "scenario": self.scenario_var.get(),
                "dry_run": self.dry_run_var.get(),
                "can2_demo": self.can2_demo_var.get(),
            },
            daemon=True,
        )
        # #region agent log
        _agent_debug_log(
            "src/can_vehicle_sim/gui.py:279",
            "gui start requested",
            {
                "can1_channel": can1_channel,
                "can1_bitrate": can1_bitrate,
                "can2_channel": can2_channel,
                "can2_bitrate": can2_bitrate,
                "scenario": self.scenario_var.get(),
                "dry_run": self.dry_run_var.get(),
                "can2_demo": self.can2_demo_var.get(),
            },
            "F,G,H",
        )
        # #endregion
        self.worker.start()
        self.state_var.set("Starting")
        self.can2_state_var.set("Starting")
        self.error_var.set("")
        self.start_button.configure(state="disabled")
        self.stop_button.configure(state="normal")

    def _run_worker(
        self,
        *,
        can1_channel: int,
        can1_bitrate: int,
        can2_channel: int,
        can2_bitrate: int,
        scenario: str,
        dry_run: bool,
        can2_demo: bool,
    ) -> None:
        try:
            self.simulator.run(
                scenario=scenario,
                dry_run=dry_run,
                network_channels={"CAN1": can1_channel, "CAN2": can2_channel},
                network_bitrates={"CAN1": can1_bitrate, "CAN2": can2_bitrate},
                dry_run_networks={"CAN2"} if can2_demo else None,
                stop_event=self.stop_event,
                status_callback=self.status_queue.put,
                status_interval_s=0.25,
                load_targets=self.load_targets,
            )
        except Exception as exc:
            self.status_queue.put(f"Simulator failed: {exc}")

    def _stop(self) -> None:
        if self.stop_event:
            self.stop_event.set()
        self.state_var.set("Stopping")
        self.can2_state_var.set("Stopping")

    def _drain_status_queue(self) -> None:
        try:
            while True:
                item = self.status_queue.get_nowait()
                if isinstance(item, str):
                    self.error_var.set(item)
                    self.state_var.set("Stopped")
                    self.can2_state_var.set("Stopped")
                    self._set_bus_load(self.can1_bus_load_bar, self.can1_bus_load_var, self.can1_bus_load_text_var, 0.0)
                    self._set_bus_load(self.can2_bus_load_bar, self.can2_bus_load_var, self.can2_bus_load_text_var, 0.0)
                    self.start_button.configure(state="normal")
                    self.stop_button.configure(state="disabled")
                    _msg_lower = item.lower()
                    if any(k in _msg_lower for k in ("not found", "removed", "not inserted", "error code -26")):
                        self._refresh_devices()
                else:
                    self._apply_status(item)
        except queue.Empty:
            pass
        self.after(250, self._drain_status_queue)

    def _apply_status(self, status: SimulatorStatus) -> None:
        self.state_var.set("Running" if status.running else "Stopped")
        self.can2_state_var.set("Running" if status.running else "Stopped")
        self.can1_counter_var.set(str(status.can1_messages_sent))
        self.can2_counter_var.set(str(status.can2_messages_sent))
        self._set_health_display(self.can1_health_var, status.can1_health)
        self._set_health_display(self.can2_health_var, status.can2_health)
        self.speed_var.set(f"{status.vehicle_speed:.1f} km/h")
        self.rpm_var.set(f"{status.engine_speed:.0f} rpm")
        self._set_bus_load(self.can1_bus_load_bar, self.can1_bus_load_var, self.can1_bus_load_text_var, status.can1_bus_load_percent)
        self._set_bus_load(self.can2_bus_load_bar, self.can2_bus_load_var, self.can2_bus_load_text_var, status.can2_bus_load_percent)
        self.error_var.set(status.last_error)
        if not status.running:
            self._set_bus_load(self.can1_bus_load_bar, self.can1_bus_load_var, self.can1_bus_load_text_var, 0.0)
            self._set_bus_load(self.can2_bus_load_bar, self.can2_bus_load_var, self.can2_bus_load_text_var, 0.0)
            self.start_button.configure(state="normal")
            self.stop_button.configure(state="disabled")

    @staticmethod
    def _set_health_display(variable: tk.StringVar, health: str) -> None:
        variable.set(health or "OK")

    def _set_bus_load(
        self,
        bar: ttk.Progressbar,
        load_var: tk.DoubleVar,
        text_var: tk.StringVar,
        percent: float,
    ) -> None:
        clamped = max(0.0, min(100.0, percent))
        load_var.set(clamped)
        text_var.set(f"{clamped:.1f} %")
        self._update_bus_load_bar(bar, clamped)

    def _export_dbc(self) -> None:
        import cantools
        from pathlib import Path

        dest = filedialog.askdirectory(title="Select folder to export DBC files into")
        if not dest:
            return
        dest_path = Path(dest)
        dbc_dir = self.config_data.dbc_directory

        by_network: dict[str, list[str]] = {}
        for dbc_file in self.config_data.dbc_files:
            src = dbc_dir / dbc_file.file
            if src.exists():
                by_network.setdefault(dbc_file.network, []).append(str(src))

        if not by_network:
            messagebox.showwarning("Export DBC", "No DBC files found to export.")
            return

        network_names = {
            "CAN1": "CAN1_Chassis_Body_ADAS",
            "CAN2": "CAN2_Powertrain_Drivetrain",
        }
        exported: list[str] = []
        try:
            for network, paths in by_network.items():
                all_messages = []
                for path in paths:
                    loaded = cantools.database.load_file(path)
                    all_messages.extend(loaded.messages)
                db = cantools.database.Database(messages=all_messages)
                out_name = f"{network_names.get(network, network)}.dbc"
                cantools.database.dump_file(db, str(dest_path / out_name))
                exported.append(out_name)
        except Exception as exc:
            messagebox.showerror("Export DBC", f"Export failed:\n{exc}")
            return

        messagebox.showinfo(
            "Export DBC",
            f"Exported to:\n{dest_path}\n\n" + "\n".join(exported),
        )

    def _on_close(self) -> None:
        if self.stop_event:
            self.stop_event.set()
        self.destroy()


def main() -> None:
    try:
        app = SimulatorGui()
        app.mainloop()
    except Exception:
        import traceback

        traceback.print_exc()
        raise


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback

        traceback.print_exc()
        input("Press Enter to close...")
        raise SystemExit(1)
