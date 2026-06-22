import os
import sys
import json
import time
import subprocess
import threading
import re
import tkinter as tk
from tkinter import filedialog, messagebox
import customtkinter

# Configure theme and appearance
customtkinter.set_appearance_mode("Dark")  # Options: "System", "Dark", "Light"
customtkinter.set_default_color_theme("blue")  # Options: "blue", "green", "dark-blue"

# Directories
APP_DIR = os.path.dirname(os.path.abspath(__file__))
LOGS_DIR = os.path.join(APP_DIR, "logs")
HISTORY_FILE = os.path.join(APP_DIR, "jobs_history.json")

os.makedirs(LOGS_DIR, exist_ok=True)

def interpret_exit_code(code):
    """
    Robocopy exit codes are a bit-mask:
    0x10 (16) Serious error. Robocopy did not copy any files.
    0x08 (8)  Several files did not copy.
    0x04 (4)  Some mismatched files or directories were detected.
    0x02 (2)  Some Extra files or directories were detected. No errors.
    0x01 (1)  One or more files were copied successfully.
    0x00 (0)  No files were copied. No errors.
    """
    if code < 0:
        if code == -1:
            return "Job terminated by user.", "warning"
        return "Internal error or failed to launch process.", "error"
    
    if code == 0:
        return "Success: Directories match (no files copied).", "success"
        
    status_parts = []
    is_error = False
    is_warning = False
    
    if code & 16:
        status_parts.append("Fatal Error (No files copied)")
        is_error = True
    if code & 8:
        status_parts.append("Failed Copies (Some files skipped)")
        is_error = True
    if code & 4:
        status_parts.append("Mismatched Files/Dirs Detected")
        is_warning = True
    if code & 2:
        status_parts.append("Extra Files Detected")
    if code & 1:
        status_parts.append("Files Copied Successfully")
        
    status_str = " | ".join(status_parts)
    
    if is_error:
        return f"Error: {status_str} (Code {code})", "error"
    elif is_warning:
        return f"Warning: {status_str} (Code {code})", "warning"
    else:
        return f"Success: {status_str} (Code {code})", "success"


class RobocopyRunner:
    """Handles running robocopy.exe in a background thread and streaming logs."""
    def __init__(self, command_args, on_line_read, on_progress, on_finish):
        self.command_args = command_args
        self.on_line_read = on_line_read
        self.on_progress = on_progress
        self.on_finish = on_finish
        self.process = None
        self.thread = None
        self.stop_requested = False
        self.pct_regex = re.compile(r"(\d+(\.\d+)?)\%")

    def start(self):
        self.thread = threading.Thread(target=self._run)
        self.thread.daemon = True
        self.thread.start()

    def _run(self):
        try:
            # Spawn Robocopy process.
            # universal_newlines (text=True) enables text reading and splits on \r and \n.
            # creationflags=subprocess.CREATE_NO_WINDOW hides the console on Windows.
            self.process = subprocess.Popen(
                self.command_args,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                creationflags=subprocess.CREATE_NO_WINDOW,
                errors='replace'
            )

            for line in self.process.stdout:
                if self.stop_requested:
                    break
                
                # Check for progress percentage
                is_progress_only = self._parse_progress(line)
                
                # Stream the output line if it's not just a spammy percentage update
                if not is_progress_only:
                    self.on_line_read(line)

            self.process.stdout.close()
            return_code = self.process.wait()
            
            if self.stop_requested:
                self.on_finish(-1)
            else:
                self.on_finish(return_code)

        except Exception as e:
            self.on_line_read(f"\n[Runner Error] Failed to run robocopy process: {str(e)}\n")
            self.on_finish(-2)

    def stop(self):
        self.stop_requested = True
        if self.process:
            try:
                # Force kill process tree on Windows
                subprocess.run(
                    f"taskkill /F /T /PID {self.process.pid}", 
                    shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )
            except Exception:
                self.process.terminate()

    def _parse_progress(self, line):
        match = self.pct_regex.search(line)
        if match:
            try:
                pct = float(match.group(1))
                if 0 <= pct <= 100:
                    self.on_progress(pct / 100.0)
                    
                    # If line contains ONLY the percentage (with spacing), filter it out
                    stripped = line.strip().replace('\r', '').replace('\n', '')
                    if stripped == f"{match.group(1)}%":
                        return True
            except ValueError:
                pass
        return False


class RobocopyApp(customtkinter.CTk):
    def __init__(self):
        super().__init__()
        
        # Window setup
        self.title("Robocopy Premium GUI")
        self.geometry("1200x800")
        self.minsize(1080, 720)
        
        # State variables
        self.active_runner = None
        self.current_job_id = None
        self.current_log_accumulator = []
        self.stats = {"total": 0, "success": 0, "warning": 0, "error": 0}
        self.history_items = []
        
        # Main layout configuration (Sidebar on left, Main content on right)
        self.grid_columnconfigure(0, weight=0, minsize=300)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        
        # Build UI panels
        self.create_sidebar()
        self.create_main_content()
        
        # Setup bindings and load initial state
        self.setup_bindings()
        self.load_history()
        self.update_command_preview()

    def create_sidebar(self):
        # Sidebar Container
        self.sidebar = customtkinter.CTkFrame(self, corner_radius=0, width=300)
        self.sidebar.grid(row=0, column=0, sticky="nsew", padx=0, pady=0)
        self.sidebar.grid_rowconfigure(4, weight=1) # History expands
        
        # App Title & Subtitle
        lbl_title = customtkinter.CTkLabel(
            self.sidebar, text="ROBOCOPY GUI", 
            font=customtkinter.CTkFont(family="Segoe UI", size=22, weight="bold")
        )
        lbl_title.grid(row=0, column=0, padx=20, pady=(20, 2), sticky="w")
        
        lbl_subtitle = customtkinter.CTkLabel(
            self.sidebar, text="Robust File Copy Utility", 
            font=customtkinter.CTkFont(family="Segoe UI", size=12), text_color="#A0AEC0"
        )
        lbl_subtitle.grid(row=1, column=0, padx=20, pady=(0, 12), sticky="w")
        
        # Statistics Dashboard
        stats_frame = customtkinter.CTkFrame(self.sidebar, fg_color="transparent")
        stats_frame.grid(row=2, column=0, padx=20, pady=10, sticky="ew")
        stats_frame.grid_columnconfigure((0, 1), weight=1)
        
        lbl_stats_hdr = customtkinter.CTkLabel(
            stats_frame, text="JOB STATISTICS", 
            font=customtkinter.CTkFont(family="Segoe UI", size=10, weight="bold"), text_color="#718096"
        )
        lbl_stats_hdr.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 5))
        
        self.stat_labels = {}
        stats_configs = [
            ("Total Runs", "total", "#E2E8F0"),
            ("Succeeded", "success", "#10B981"),
            ("Warnings", "warning", "#F59E0B"),
            ("Failures", "error", "#EF4444")
        ]
        
        for idx, (label_text, key, color) in enumerate(stats_configs):
            r = (idx // 2) + 1
            c = idx % 2
            
            card = customtkinter.CTkFrame(stats_frame, height=50, fg_color="#1A202C")
            card.grid(row=r, column=c, padx=3, pady=3, sticky="nsew")
            card.grid_propagate(False)
            card.grid_columnconfigure(0, weight=1)
            
            lbl_val = customtkinter.CTkLabel(
                card, text="0", text_color=color,
                font=customtkinter.CTkFont(family="Segoe UI", size=18, weight="bold")
            )
            lbl_val.grid(row=0, column=0, pady=(3, 0))
            
            lbl_txt = customtkinter.CTkLabel(
                card, text=label_text, text_color="#718096",
                font=customtkinter.CTkFont(family="Segoe UI", size=9)
            )
            lbl_txt.grid(row=1, column=0, pady=(0, 2))
            
            self.stat_labels[key] = lbl_val
            
        # Job History Section
        lbl_hist_hdr = customtkinter.CTkLabel(
            self.sidebar, text="JOB HISTORY", 
            font=customtkinter.CTkFont(family="Segoe UI", size=10, weight="bold"), text_color="#718096"
        )
        lbl_hist_hdr.grid(row=3, column=0, padx=20, pady=(15, 2), sticky="w")
        
        self.history_frame = customtkinter.CTkScrollableFrame(self.sidebar, label_text="")
        self.history_frame.grid(row=4, column=0, padx=15, pady=5, sticky="nsew")
        
        # Bottom controls (Theme selector + Clear History)
        self.bottom_sidebar = customtkinter.CTkFrame(self.sidebar, fg_color="transparent")
        self.bottom_sidebar.grid(row=5, column=0, padx=20, pady=15, sticky="ew")
        self.bottom_sidebar.grid_columnconfigure(0, weight=1)
        
        lbl_theme = customtkinter.CTkLabel(self.bottom_sidebar, text="Theme:", anchor="w", font=customtkinter.CTkFont(size=11))
        lbl_theme.grid(row=0, column=0, sticky="w")
        
        self.opt_theme = customtkinter.CTkOptionMenu(
            self.bottom_sidebar, values=["Dark", "Light", "System"],
            command=self.change_appearance_mode, height=26
        )
        self.opt_theme.grid(row=1, column=0, pady=(2, 12), sticky="ew")
        
        btn_clear_hist = customtkinter.CTkButton(
            self.bottom_sidebar, text="Clear Job History", 
            fg_color="#2D3748", hover_color="#4A5568", height=28,
            command=self.confirm_clear_history
        )
        btn_clear_hist.grid(row=2, column=0, sticky="ew")

    def create_main_content(self):
        self.main_content = customtkinter.CTkFrame(self, fg_color="transparent")
        self.main_content.grid(row=0, column=1, sticky="nsew", padx=20, pady=20)
        self.main_content.grid_columnconfigure(0, weight=1)
        self.main_content.grid_rowconfigure(3, weight=1) # Output console stretches
        
        # ---- 1. Directories Selection Card ----
        dir_frame = customtkinter.CTkFrame(self.main_content)
        dir_frame.grid(row=0, column=0, sticky="ew", padx=0, pady=(0, 12))
        dir_frame.grid_columnconfigure(1, weight=1)
        
        # Source Directory Row
        lbl_src = customtkinter.CTkLabel(dir_frame, text="Source Folder:", font=customtkinter.CTkFont(weight="bold"))
        lbl_src.grid(row=0, column=0, padx=(15, 10), pady=(15, 5), sticky="w")
        
        self.entry_src = customtkinter.CTkEntry(dir_frame, placeholder_text="Path to source directory...")
        self.entry_src.grid(row=0, column=1, padx=10, pady=(15, 5), sticky="ew")
        
        btn_browse_src = customtkinter.CTkButton(dir_frame, text="Browse...", width=90, command=lambda: self.browse_folder(self.entry_src))
        btn_browse_src.grid(row=0, column=2, padx=(5, 15), pady=(15, 5))
        
        # Destination Directory Row
        lbl_dst = customtkinter.CTkLabel(dir_frame, text="Destination Folder:", font=customtkinter.CTkFont(weight="bold"))
        lbl_dst.grid(row=1, column=0, padx=(15, 10), pady=(5, 15), sticky="w")
        
        self.entry_dst = customtkinter.CTkEntry(dir_frame, placeholder_text="Path to destination directory...")
        self.entry_dst.grid(row=1, column=1, padx=10, pady=(5, 15), sticky="ew")
        
        btn_browse_dst = customtkinter.CTkButton(dir_frame, text="Browse...", width=90, command=lambda: self.browse_folder(self.entry_dst))
        btn_browse_dst.grid(row=1, column=2, padx=(5, 15), pady=(5, 15))
        
        # Swap Paths button
        btn_swap = customtkinter.CTkButton(
            dir_frame, text="⇄ Swap Paths", width=100, fg_color="#2D3748", hover_color="#4A5568",
            command=self.swap_paths
        )
        btn_swap.grid(row=0, column=3, rowspan=2, padx=(0, 15), pady=15, sticky="ns")
        
        # ---- 2. Tabbed Options Card ----
        self.tabview = customtkinter.CTkTabview(self.main_content, height=180)
        self.tabview.grid(row=1, column=0, sticky="ew", padx=0, pady=(0, 12))
        
        self.tab_copy = self.tabview.add("Copy Options")
        self.tab_filter = self.tabview.add("Filters")
        self.tab_perf = self.tabview.add("Performance & Logs")
        
        self.setup_copy_tab()
        self.setup_filter_tab()
        self.setup_perf_tab()
        
        # ---- 3. Preview & Controls Card ----
        preview_panel = customtkinter.CTkFrame(self.main_content)
        preview_panel.grid(row=2, column=0, sticky="ew", padx=0, pady=(0, 12))
        preview_panel.grid_columnconfigure(1, weight=1)
        
        lbl_preview = customtkinter.CTkLabel(preview_panel, text="Command:", font=customtkinter.CTkFont(weight="bold"))
        lbl_preview.grid(row=0, column=0, padx=(15, 10), pady=15, sticky="w")
        
        self.entry_preview = customtkinter.CTkEntry(preview_panel, fg_color="#1A202C", text_color="#00D2FF", font=("Consolas", 11))
        self.entry_preview.grid(row=0, column=1, padx=10, pady=15, sticky="ew")
        
        self.btn_start = customtkinter.CTkButton(
            preview_panel, text="▶ Start Copy", fg_color="#10B981", hover_color="#059669", 
            font=customtkinter.CTkFont(weight="bold"), width=120, command=self.start_copy
        )
        self.btn_start.grid(row=0, column=2, padx=(5, 5), pady=15)
        
        self.btn_stop = customtkinter.CTkButton(
            preview_panel, text="■ Stop Copy", fg_color="#EF4444", hover_color="#DC2626", 
            font=customtkinter.CTkFont(weight="bold"), width=120, command=self.stop_copy
        )
        self.btn_stop.grid(row=0, column=3, padx=(5, 15), pady=15)
        self.btn_stop.configure(state="disabled")
        
        # ---- 4. Live Terminal Panel ----
        terminal_panel = customtkinter.CTkFrame(self.main_content)
        terminal_panel.grid(row=3, column=0, sticky="nsew", padx=0, pady=0)
        terminal_panel.grid_columnconfigure(0, weight=1)
        terminal_panel.grid_rowconfigure(2, weight=1) # Terminal Textbox stretches
        
        # Progress Bar Header Row
        progress_frame = customtkinter.CTkFrame(terminal_panel, fg_color="transparent")
        progress_frame.grid(row=0, column=0, sticky="ew", padx=15, pady=(10, 5))
        progress_frame.grid_columnconfigure(0, weight=1)
        
        self.progress_bar = customtkinter.CTkProgressBar(progress_frame, orientation="horizontal", progress_color="#10B981")
        self.progress_bar.grid(row=0, column=0, sticky="ew", pady=(5, 0))
        self.progress_bar.set(0.0)
        
        self.progress_label = customtkinter.CTkLabel(progress_frame, text="Status: Idle", font=customtkinter.CTkFont(size=11, weight="bold"))
        self.progress_label.grid(row=0, column=1, padx=(15, 0), pady=0, sticky="e")
        
        # Sub-status detail label (exit code info)
        self.lbl_status_desc = customtkinter.CTkLabel(
            terminal_panel, text="", font=customtkinter.CTkFont(size=12, weight="bold"), anchor="w"
        )
        self.lbl_status_desc.grid(row=1, column=0, padx=15, pady=(0, 5), sticky="ew")
        
        # Console Textbox
        self.console = customtkinter.CTkTextbox(
            terminal_panel, font=("Consolas", 11), text_color="#E2E8F0", fg_color="#0F172A"
        )
        self.console.grid(row=2, column=0, sticky="nsew", padx=15, pady=(0, 10))
        self.console.configure(state="disabled")
        
        # Styles configs
        self.console.tag_config("dir", foreground="#38BDF8") # Sky blue
        self.console.tag_config("file", foreground="#34D399") # Emerald green
        self.console.tag_config("error", foreground="#F87171") # Soft red
        self.console.tag_config("warning", foreground="#FBBF24") # Soft yellow
        self.console.tag_config("stats", foreground="#94A3B8") # Slate gray
        self.console.tag_config("header", foreground="#C084FC") # Purple
        self.console.tag_config("title", foreground="#F472B6") # Pink
        
        # Action Buttons row below console
        console_ctrls = customtkinter.CTkFrame(terminal_panel, fg_color="transparent")
        console_ctrls.grid(row=3, column=0, sticky="ew", padx=15, pady=(0, 10))
        
        self.auto_scroll_var = tk.BooleanVar(value=True)
        chk_scroll = customtkinter.CTkCheckBox(console_ctrls, text="Auto-scroll console", variable=self.auto_scroll_var, font=customtkinter.CTkFont(size=11))
        chk_scroll.grid(row=0, column=0, padx=0, pady=0)
        
        btn_clear = customtkinter.CTkButton(
            console_ctrls, text="Clear Logs", width=90, height=26, fg_color="#334155", hover_color="#475569",
            command=self.clear_console
        )
        btn_clear.grid(row=0, column=1, padx=(20, 5), pady=0)
        
        btn_copy = customtkinter.CTkButton(
            console_ctrls, text="Copy to Clipboard", width=125, height=26, fg_color="#334155", hover_color="#475569",
            command=self.copy_console_to_clipboard
        )
        btn_copy.grid(row=0, column=2, padx=5, pady=0)
        
        btn_save_log = customtkinter.CTkButton(
            console_ctrls, text="Export Console Log...", width=140, height=26, fg_color="#334155", hover_color="#475569",
            command=self.save_console_log
        )
        btn_save_log.grid(row=0, column=3, padx=5, pady=0)

    def setup_copy_tab(self):
        tab = self.tab_copy
        tab.grid_columnconfigure((0, 1, 2), weight=1)
        
        # Column 0: Copy modes
        self.opt_s = customtkinter.CTkCheckBox(tab, text="Copy subdirs (exclude empty) [/S]", command=self.on_checkbox_s)
        self.opt_s.grid(row=0, column=0, padx=15, pady=(15, 8), sticky="w")
        
        self.opt_e = customtkinter.CTkCheckBox(tab, text="Copy subdirs (include empty) [/E]", command=self.on_checkbox_e)
        self.opt_e.grid(row=1, column=0, padx=15, pady=8, sticky="w")
        
        # Column 1: Sync/Cleanup Options
        self.opt_purge = customtkinter.CTkCheckBox(tab, text="Purge destination (delete extras) [/PURGE]", command=self.on_checkbox_purge)
        self.opt_purge.grid(row=0, column=1, padx=15, pady=(15, 8), sticky="w")
        
        self.opt_mir = customtkinter.CTkCheckBox(tab, text="Mirror directory tree [/MIR]", command=self.on_checkbox_mir)
        self.opt_mir.grid(row=1, column=1, padx=15, pady=8, sticky="w")
        
        # Column 2: File copy options
        self.opt_z = customtkinter.CTkCheckBox(tab, text="Restartable mode [/Z]")
        self.opt_z.grid(row=0, column=2, padx=15, pady=(15, 8), sticky="w")
        
        self.opt_b = customtkinter.CTkCheckBox(tab, text="Backup mode [/B]")
        self.opt_b.grid(row=1, column=2, padx=15, pady=8, sticky="w")
        
        # Copy Flags (Row 2)
        lbl_flags = customtkinter.CTkLabel(tab, text="Copy Flags [/COPY:DATSOU]:", font=customtkinter.CTkFont(size=11))
        lbl_flags.grid(row=2, column=0, padx=15, pady=(5, 15), sticky="w")
        self.entry_flags = customtkinter.CTkEntry(tab, width=70)
        self.entry_flags.insert(0, "DAT")
        self.entry_flags.grid(row=2, column=0, padx=(170, 15), pady=(5, 15), sticky="w")

    def setup_filter_tab(self):
        tab = self.tab_filter
        tab.grid_columnconfigure((0, 1), weight=1)
        
        # Row 0: Exclude Files
        lbl_xf = customtkinter.CTkLabel(tab, text="Exclude Files [/XF]:")
        lbl_xf.grid(row=0, column=0, padx=15, pady=(15, 5), sticky="w")
        self.entry_xf = customtkinter.CTkEntry(tab, placeholder_text="e.g. *.tmp *.bak *.log", width=420)
        self.entry_xf.grid(row=0, column=0, padx=(140, 15), pady=(15, 5), sticky="ew")
        
        # Row 1: Exclude Directories
        lbl_xd = customtkinter.CTkLabel(tab, text="Exclude Folders [/XD]:")
        lbl_xd.grid(row=1, column=0, padx=15, pady=5, sticky="w")
        self.entry_xd = customtkinter.CTkEntry(tab, placeholder_text="e.g. node_modules .git .idea", width=420)
        self.entry_xd.grid(row=1, column=0, padx=(140, 15), pady=5, sticky="ew")
        
        # Row 2: Age Exclusions
        self.opt_xo = customtkinter.CTkCheckBox(tab, text="Exclude Older files [/XO]")
        self.opt_xo.grid(row=2, column=0, padx=15, pady=10, sticky="w")
        self.opt_xn = customtkinter.CTkCheckBox(tab, text="Exclude Newer files [/XN]")
        self.opt_xn.grid(row=2, column=1, padx=15, pady=10, sticky="w")
        
        # Row 3: Sizes
        lbl_max = customtkinter.CTkLabel(tab, text="Max File Size (bytes) [/MAX]:")
        lbl_max.grid(row=3, column=0, padx=15, pady=(5, 15), sticky="w")
        self.entry_max = customtkinter.CTkEntry(tab, placeholder_text="Max size in bytes", width=140)
        self.entry_max.grid(row=3, column=0, padx=(180, 15), pady=(5, 15), sticky="w")
        
        lbl_min = customtkinter.CTkLabel(tab, text="Min File Size (bytes) [/MIN]:")
        lbl_min.grid(row=3, column=1, padx=15, pady=(5, 15), sticky="w")
        self.entry_min = customtkinter.CTkEntry(tab, placeholder_text="Min size in bytes", width=140)
        self.entry_min.grid(row=3, column=1, padx=(180, 15), pady=(5, 15), sticky="w")

    def setup_perf_tab(self):
        tab = self.tab_perf
        tab.grid_columnconfigure((0, 1, 2), weight=1)
        
        # Row 0: Performance Toggles
        self.opt_mt = customtkinter.CTkCheckBox(tab, text="Threads [/MT]:", command=self.toggle_mt)
        self.opt_mt.grid(row=0, column=0, padx=15, pady=(15, 5), sticky="w")
        self.entry_mt = customtkinter.CTkEntry(tab, width=50)
        self.entry_mt.insert(0, "8")
        self.entry_mt.grid(row=0, column=0, padx=(120, 15), pady=(15, 5), sticky="w")
        
        self.opt_r = customtkinter.CTkCheckBox(tab, text="Retries [/R]:", command=self.toggle_r)
        self.opt_r.grid(row=0, column=1, padx=15, pady=(15, 5), sticky="w")
        self.entry_r = customtkinter.CTkEntry(tab, width=50)
        self.entry_r.insert(0, "10")
        self.entry_r.grid(row=0, column=1, padx=(110, 15), pady=(15, 5), sticky="w")
        
        self.opt_w = customtkinter.CTkCheckBox(tab, text="Wait (sec) [/W]:", command=self.toggle_w)
        self.opt_w.grid(row=0, column=2, padx=15, pady=(15, 5), sticky="w")
        self.entry_w = customtkinter.CTkEntry(tab, width=50)
        self.entry_w.insert(0, "30")
        self.entry_w.grid(row=0, column=2, padx=(130, 15), pady=(15, 5), sticky="w")
        
        # Row 1: Output list modifications
        self.opt_nfl = customtkinter.CTkCheckBox(tab, text="No File List [/NFL]")
        self.opt_nfl.grid(row=1, column=0, padx=15, pady=8, sticky="w")
        
        self.opt_ndl = customtkinter.CTkCheckBox(tab, text="No Dir List [/NDL]")
        self.opt_ndl.grid(row=1, column=1, padx=15, pady=8, sticky="w")
        
        self.opt_l = customtkinter.CTkCheckBox(tab, text="Dry Run (list only) [/L]")
        self.opt_l.grid(row=1, column=2, padx=15, pady=8, sticky="w")
        
        # Row 2: TEE and Custom Logging
        self.opt_tee = customtkinter.CTkCheckBox(tab, text="Tee output [/TEE]")
        self.opt_tee.grid(row=2, column=0, padx=15, pady=(5, 15), sticky="w")
        
        self.opt_log_file = customtkinter.CTkCheckBox(tab, text="Log to file [/LOG]:", command=self.toggle_log_file)
        self.opt_log_file.grid(row=2, column=1, padx=15, pady=(5, 15), sticky="w")
        self.entry_log_file = customtkinter.CTkEntry(tab, placeholder_text="Path to log file...", width=160)
        self.entry_log_file.grid(row=2, column=1, padx=(150, 15), pady=(5, 15), sticky="w")
        self.entry_log_file.configure(state="disabled")
        
        self.btn_log_file_browse = customtkinter.CTkButton(tab, text="...", width=30, command=self.browse_log_file)
        self.btn_log_file_browse.grid(row=2, column=1, padx=(320, 15), pady=(5, 15), sticky="w")
        self.btn_log_file_browse.configure(state="disabled")
        
        # Defaults
        self.opt_mt.select()
        self.opt_r.select()
        self.opt_w.select()

    def on_checkbox_mir(self):
        if self.opt_mir.get():
            self.opt_e.select()
            self.opt_e.configure(state="disabled")
            self.opt_purge.select()
            self.opt_purge.configure(state="disabled")
            self.opt_s.deselect()
            self.opt_s.configure(state="disabled")
        else:
            self.opt_e.configure(state="normal")
            self.opt_purge.configure(state="normal")
            self.opt_s.configure(state="normal")
            if self.opt_e.get():
                self.opt_s.deselect()
                self.opt_s.configure(state="disabled")
        self.update_command_preview()

    def on_checkbox_e(self):
        if self.opt_e.get():
            self.opt_s.deselect()
            self.opt_s.configure(state="disabled")
        else:
            self.opt_s.configure(state="normal")
        self.update_command_preview()

    def on_checkbox_s(self):
        if self.opt_s.get():
            self.opt_e.deselect()
            self.opt_e.configure(state="disabled")
        else:
            self.opt_e.configure(state="normal")
        self.update_command_preview()

    def on_checkbox_purge(self):
        self.update_command_preview()

    def toggle_mt(self):
        self.entry_mt.configure(state="normal" if self.opt_mt.get() else "disabled")
        self.update_command_preview()
        
    def toggle_r(self):
        self.entry_r.configure(state="normal" if self.opt_r.get() else "disabled")
        self.update_command_preview()

    def toggle_w(self):
        self.entry_w.configure(state="normal" if self.opt_w.get() else "disabled")
        self.update_command_preview()

    def toggle_log_file(self):
        active = self.opt_log_file.get()
        self.entry_log_file.configure(state="normal" if active else "disabled")
        self.btn_log_file_browse.configure(state="normal" if active else "disabled")
        self.update_command_preview()

    def setup_bindings(self):
        # Update command preview when options are changed
        entries = [
            self.entry_src, self.entry_dst, self.entry_flags, 
            self.entry_xf, self.entry_xd, self.entry_max, 
            self.entry_min, self.entry_mt, self.entry_r, 
            self.entry_w, self.entry_log_file
        ]
        for e in entries:
            e.bind("<KeyRelease>", lambda ev: self.update_command_preview())
            
        checkboxes = [
            self.opt_z, self.opt_b, self.opt_xo, self.opt_xn,
            self.opt_nfl, self.opt_ndl, self.opt_l, self.opt_tee
        ]
        for cb in checkboxes:
            cb.configure(command=self.update_command_preview)

    def change_appearance_mode(self, mode: str):
        customtkinter.set_appearance_mode(mode)

    def browse_folder(self, entry_widget):
        path = filedialog.askdirectory(parent=self, initialdir=os.getcwd())
        if path:
            path = os.path.normpath(path)
            entry_widget.delete(0, "end")
            entry_widget.insert(0, path)
            self.update_command_preview()

    def browse_log_file(self):
        path = filedialog.asksaveasfilename(
            parent=self, defaultextension=".txt",
            filetypes=[("Text Files", "*.txt"), ("All Files", "*.*")],
            title="Specify Output Log File"
        )
        if path:
            path = os.path.normpath(path)
            self.entry_log_file.delete(0, "end")
            self.entry_log_file.insert(0, path)
            self.update_command_preview()

    def swap_paths(self):
        src = self.entry_src.get()
        dst = self.entry_dst.get()
        self.entry_src.delete(0, "end")
        self.entry_src.insert(0, dst)
        self.entry_dst.delete(0, "end")
        self.entry_dst.insert(0, src)
        self.update_command_preview()

    def build_arguments(self):
        src = self.entry_src.get().strip()
        dst = self.entry_dst.get().strip()
        
        preview_src = f'"{src}"' if src else '"[Source Folder]"'
        preview_dst = f'"{dst}"' if dst else '"[Destination Folder]"'
        
        args = ["robocopy", src if src else "[Source]", dst if dst else "[Destination]"]
        preview_args = ["robocopy", preview_src, preview_dst]
        
        # Mirroring / subdirs
        if self.opt_mir.get():
            args.append("/MIR")
            preview_args.append("/MIR")
        else:
            if self.opt_e.get():
                args.append("/E")
                preview_args.append("/E")
            elif self.opt_s.get():
                args.append("/S")
                preview_args.append("/S")
            if self.opt_purge.get():
                args.append("/PURGE")
                preview_args.append("/PURGE")
                
        if self.opt_z.get():
            args.append("/Z")
            preview_args.append("/Z")
        if self.opt_b.get():
            args.append("/B")
            preview_args.append("/B")
            
        flags = self.entry_flags.get().strip()
        if flags and flags != "DAT":
            args.append(f"/COPY:{flags}")
            preview_args.append(f"/COPY:{flags}")
            
        # Filters
        xf = self.entry_xf.get().strip()
        if xf:
            args.extend(["/XF"] + xf.split())
            preview_args.append(f'/XF "{xf}"')
            
        xd = self.entry_xd.get().strip()
        if xd:
            args.extend(["/XD"] + xd.split())
            preview_args.append(f'/XD "{xd}"')
            
        if self.opt_xo.get():
            args.append("/XO")
            preview_args.append("/XO")
        if self.opt_xn.get():
            args.append("/XN")
            preview_args.append("/XN")
            
        max_sz = self.entry_max.get().strip()
        if max_sz:
            args.append(f"/MAX:{max_sz}")
            preview_args.append(f"/MAX:{max_sz}")
            
        min_sz = self.entry_min.get().strip()
        if min_sz:
            args.append(f"/MIN:{min_sz}")
            preview_args.append(f"/MIN:{min_sz}")
            
        # Threads
        if self.opt_mt.get():
            mt_val = self.entry_mt.get().strip()
            args.append(f"/MT:{mt_val}" if mt_val else "/MT")
            preview_args.append(f"/MT:{mt_val}" if mt_val else "/MT")
            
        # Retries
        if self.opt_r.get():
            r_val = self.entry_r.get().strip()
            args.append(f"/R:{r_val}" if r_val else "/R:0")
            preview_args.append(f"/R:{r_val}" if r_val else "/R:0")
            
        # Wait times
        if self.opt_w.get():
            w_val = self.entry_w.get().strip()
            args.append(f"/W:{w_val}" if w_val else "/W:0")
            preview_args.append(f"/W:{w_val}" if w_val else "/W:0")
            
        # Output controls
        if self.opt_nfl.get():
            args.append("/NFL")
            preview_args.append("/NFL")
        if self.opt_ndl.get():
            args.append("/NDL")
            preview_args.append("/NDL")
        if self.opt_l.get():
            args.append("/L")
            preview_args.append("/L")
        if self.opt_tee.get():
            args.append("/TEE")
            preview_args.append("/TEE")
            
        # Log to file
        if self.opt_log_file.get():
            lf = self.entry_log_file.get().strip()
            if lf:
                args.append(f"/LOG:{lf}")
                preview_args.append(f'/LOG:"{lf}"')
                
        return args, " ".join(preview_args)

    def update_command_preview(self):
        _, preview_str = self.build_arguments()
        self.entry_preview.configure(state="normal")
        self.entry_preview.delete(0, "end")
        self.entry_preview.insert(0, preview_str)
        self.entry_preview.configure(state="readonly")

    def start_copy(self):
        src = self.entry_src.get().strip()
        dst = self.entry_dst.get().strip()
        
        if not src or not dst:
            messagebox.showerror("Error", "Please select both Source and Destination folders.")
            return
            
        if not os.path.exists(src):
            messagebox.showerror("Error", "The Source folder does not exist.")
            return
            
        args, _ = self.build_arguments()
        
        # Lock UI
        self.btn_start.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self.entry_src.configure(state="disabled")
        self.entry_dst.configure(state="disabled")
        self.tabview.configure(state="disabled")
        
        self.clear_console()
        self.progress_bar.set(0.0)
        self.progress_label.configure(text="Status: Starting...")
        self.lbl_status_desc.configure(text="Copying files...", text_color="#00D2FF")
        
        self.current_job_id = f"job_{int(time.time())}"
        self.current_log_accumulator = []
        
        # Print header
        hdr = f"===============================================================================\n"
        hdr += f" JOB ID: {self.current_job_id} | STARTED: {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
        hdr += f" Command: {' '.join(args)}\n"
        hdr += f"===============================================================================\n\n"
        self.append_to_console(hdr, "header")
        
        self.active_runner = RobocopyRunner(
            args,
            on_line_read=self.on_line_read,
            on_progress=self.on_progress,
            on_finish=self.on_finish
        )
        self.active_runner.start()

    def stop_copy(self):
        if self.active_runner:
            if messagebox.askyesno("Confirm Stop", "Are you sure you want to stop the copy process?"):
                self.active_runner.stop()
                self.btn_stop.configure(state="disabled")
                self.progress_label.configure(text="Status: Stopping...")

    def on_line_read(self, line):
        self.current_log_accumulator.append(line)
        # Force UI update safely
        self.after(0, self.append_to_console, line)

    def on_progress(self, pct):
        self.after(0, self.progress_bar.set, pct)
        self.after(0, lambda: self.progress_label.configure(text=f"Status: Copying ({int(pct * 100)}%)"))

    def on_finish(self, exit_code):
        self.after(0, self.handle_job_finished, exit_code)

    def handle_job_finished(self, exit_code):
        status_text, status_type = interpret_exit_code(exit_code)
        
        # Update metrics
        self.stats["total"] += 1
        if status_type == "success":
            color = "#10B981"
            self.stats["success"] += 1
        elif status_type == "warning":
            color = "#F59E0B"
            self.stats["warning"] += 1
        else:
            color = "#EF4444"
            self.stats["error"] += 1
            
        self.update_stats_display()
        
        self.progress_bar.set(1.0 if status_type == "success" else self.progress_bar.get())
        self.progress_label.configure(text="Status: Finished")
        self.lbl_status_desc.configure(text=status_text, text_color=color)
        
        # Save output logs to logs folder
        log_file_path = os.path.join(LOGS_DIR, f"{self.current_job_id}.log")
        log_content = "".join(self.current_log_accumulator)
        try:
            with open(log_file_path, "w", encoding="utf-8") as f:
                f.write(log_content)
        except Exception as e:
            self.append_to_console(f"\n[UI Error] Failed to write log file: {str(e)}\n", "error")
            
        # Append completion footer
        footer = f"\n===============================================================================\n"
        footer += f" FINISHED: {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
        footer += f" Result: {status_text}\n"
        footer += f"===============================================================================\n"
        self.append_to_console(footer, "header")
        
        # Create history entry
        job_record = {
            "id": self.current_job_id,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "source": self.entry_src.get(),
            "destination": self.entry_dst.get(),
            "command": self.entry_preview.get(),
            "exit_code": exit_code,
            "status_text": status_text,
            "status_type": status_type,
            "log_file": log_file_path,
            "options": self.get_ui_options_dict()
        }
        self.history_items.insert(0, job_record)
        self.save_history()
        self.render_history_list()
        
        # Re-enable inputs
        self.btn_start.configure(state="normal")
        self.btn_stop.configure(state="disabled")
        self.entry_src.configure(state="normal")
        self.entry_dst.configure(state="normal")
        self.tabview.configure(state="normal")
        
        # Reapply tab states
        self.on_checkbox_mir()
        self.toggle_mt()
        self.toggle_r()
        self.toggle_w()
        self.toggle_log_file()
        
        self.active_runner = None

    def get_ui_options_dict(self):
        return {
            "source": self.entry_src.get(),
            "destination": self.entry_dst.get(),
            "s": self.opt_s.get(),
            "e": self.opt_e.get(),
            "mir": self.opt_mir.get(),
            "purge": self.opt_purge.get(),
            "z": self.opt_z.get(),
            "b": self.opt_b.get(),
            "flags": self.entry_flags.get(),
            "xf": self.entry_xf.get(),
            "xd": self.entry_xd.get(),
            "xo": self.opt_xo.get(),
            "xn": self.opt_xn.get(),
            "max": self.entry_max.get(),
            "min": self.entry_min.get(),
            "mt": self.opt_mt.get(),
            "mt_val": self.entry_mt.get(),
            "r": self.opt_r.get(),
            "r_val": self.entry_r.get(),
            "w": self.opt_w.get(),
            "w_val": self.entry_w.get(),
            "nfl": self.opt_nfl.get(),
            "ndl": self.opt_ndl.get(),
            "l": self.opt_l.get(),
            "tee": self.opt_tee.get(),
            "log_file": self.opt_log_file.get(),
            "log_file_val": self.entry_log_file.get()
        }

    def load_ui_options_dict(self, opt):
        def set_val(widget, val):
            widget.configure(state="normal")
            widget.delete(0, "end")
            widget.insert(0, val if val is not None else "")
            
        def set_state(cb, state):
            if state:
                cb.select()
            else:
                cb.deselect()
                
        set_val(self.entry_src, opt.get("source", ""))
        set_val(self.entry_dst, opt.get("destination", ""))
        set_val(self.entry_flags, opt.get("flags", "DAT"))
        set_val(self.entry_xf, opt.get("xf", ""))
        set_val(self.entry_xd, opt.get("xd", ""))
        set_val(self.entry_max, opt.get("max", ""))
        set_val(self.entry_min, opt.get("min", ""))
        set_val(self.entry_mt, opt.get("mt_val", "8"))
        set_val(self.entry_r, opt.get("r_val", "10"))
        set_val(self.entry_w, opt.get("w_val", "30"))
        set_val(self.entry_log_file, opt.get("log_file_val", ""))
        
        set_state(self.opt_s, opt.get("s", False))
        set_state(self.opt_e, opt.get("e", False))
        set_state(self.opt_mir, opt.get("mir", False))
        set_state(self.opt_purge, opt.get("purge", False))
        set_state(self.opt_z, opt.get("z", False))
        set_state(self.opt_b, opt.get("b", False))
        set_state(self.opt_xo, opt.get("xo", False))
        set_state(self.opt_xn, opt.get("xn", False))
        set_state(self.opt_mt, opt.get("mt", True))
        set_state(self.opt_r, opt.get("r", True))
        set_state(self.opt_w, opt.get("w", True))
        set_state(self.opt_nfl, opt.get("nfl", False))
        set_state(self.opt_ndl, opt.get("ndl", False))
        set_state(self.opt_l, opt.get("l", False))
        set_state(self.opt_tee, opt.get("tee", False))
        set_state(self.opt_log_file, opt.get("log_file", False))
        
        self.on_checkbox_mir()
        self.toggle_mt()
        self.toggle_r()
        self.toggle_w()
        self.toggle_log_file()
        self.update_command_preview()

    def load_history(self):
        if os.path.exists(HISTORY_FILE):
            try:
                with open(HISTORY_FILE, "r") as f:
                    self.history_items = json.load(f)
            except Exception:
                self.history_items = []
                
        # Count stats
        self.stats = {"total": 0, "success": 0, "warning": 0, "error": 0}
        for item in self.history_items:
            self.stats["total"] += 1
            st_type = item.get("status_type", "error")
            if st_type in self.stats:
                self.stats[st_type] += 1
                
        self.update_stats_display()
        self.render_history_list()

    def save_history(self):
        try:
            with open(HISTORY_FILE, "w") as f:
                json.dump(self.history_items, f, indent=2)
        except Exception as e:
            print(f"Error saving history: {e}")

    def update_stats_display(self):
        for key, val in self.stats.items():
            if key in self.stat_labels:
                self.stat_labels[key].configure(text=str(val))

    def render_history_list(self):
        for child in self.history_frame.winfo_children():
            child.destroy()
            
        if not self.history_items:
            lbl = customtkinter.CTkLabel(self.history_frame, text="No job history", text_color="#718096", font=customtkinter.CTkFont(size=11))
            lbl.grid(row=0, column=0, padx=10, pady=20, sticky="ew")
            return
            
        for idx, item in enumerate(self.history_items):
            card = customtkinter.CTkFrame(self.history_frame, fg_color="#1D2432", corner_radius=6)
            card.grid(row=idx, column=0, padx=5, pady=4, sticky="ew")
            card.grid_columnconfigure(0, weight=1)
            
            color_map = {"success": "#10B981", "warning": "#F59E0B", "error": "#EF4444"}
            color = color_map.get(item.get("status_type", "error"), "#EF4444")
            
            lbl_time = customtkinter.CTkLabel(card, text=item.get("timestamp", ""), text_color="#718096", font=customtkinter.CTkFont(size=9))
            lbl_time.grid(row=0, column=0, padx=10, pady=(6, 2), sticky="w")
            
            src_name = os.path.basename(item.get("source", "")) or item.get("source", "")
            dst_name = os.path.basename(item.get("destination", "")) or item.get("destination", "")
            path_text = f"{src_name} ➔ {dst_name}"
            
            lbl_paths = customtkinter.CTkLabel(card, text=path_text, text_color="#F1F5F9", font=customtkinter.CTkFont(size=11, weight="bold"), anchor="w")
            lbl_paths.grid(row=1, column=0, padx=10, pady=(0, 2), sticky="ew")
            
            lbl_status = customtkinter.CTkLabel(card, text=item.get("status_text", ""), text_color=color, font=customtkinter.CTkFont(size=10), anchor="w")
            lbl_status.grid(row=2, column=0, padx=10, pady=(0, 6), sticky="ew")
            
            # Click events
            def make_handler(data):
                return lambda e: self.load_historical_job(data)
                
            handler = make_handler(item)
            card.bind("<Button-1>", handler)
            lbl_time.bind("<Button-1>", handler)
            lbl_paths.bind("<Button-1>", handler)
            lbl_status.bind("<Button-1>", handler)
            
            # Hover bindings
            def hover_in(c):
                return lambda e: c.configure(fg_color="#2D3748")
            def hover_out(c):
                return lambda e: c.configure(fg_color="#1D2432")
                
            card.bind("<Enter>", hover_in(card))
            card.bind("<Leave>", hover_out(card))

    def load_historical_job(self, data):
        # Do not load if currently copying
        if self.active_runner is not None:
            return
            
        self.load_ui_options_dict(data.get("options", {}))
        
        self.clear_console()
        status_type = data.get("status_type", "error")
        color_map = {"success": "#10B981", "warning": "#F59E0B", "error": "#EF4444"}
        color = color_map.get(status_type, "#EF4444")
        self.lbl_status_desc.configure(text=data.get("status_text", ""), text_color=color)
        
        self.append_to_console(f"--- LOADED PAST COPY RUN LOG ({data.get('timestamp')}) ---\n\n", "header")
        
        log_file = data.get("log_file", "")
        if log_file and os.path.exists(log_file):
            try:
                with open(log_file, "r", encoding="utf-8") as f:
                    log_text = f.read()
                self.append_to_console(log_text)
            except Exception as e:
                self.append_to_console(f"[UI Error] Could not read stored log file: {str(e)}", "error")
        else:
            self.append_to_console("[UI Error] Stored log file not found on disk.", "error")

    def confirm_clear_history(self):
        if not self.history_items:
            return
            
        if messagebox.askyesno("Clear Job History", "Are you sure you want to clear all job history and deleted stored logs?"):
            self.history_items = []
            self.save_history()
            
            try:
                for f in os.listdir(LOGS_DIR):
                    os.remove(os.path.join(LOGS_DIR, f))
            except Exception:
                pass
                
            self.load_history()
            self.clear_console()
            self.lbl_status_desc.configure(text="")
            messagebox.showinfo("History Cleared", "Job history has been successfully cleared.")

    def clear_console(self):
        self.console.configure(state="normal")
        self.console.delete("1.0", "end")
        self.console.configure(state="disabled")

    def copy_console_to_clipboard(self):
        self.clipboard_clear()
        self.clipboard_append(self.console.get("1.0", "end"))
        messagebox.showinfo("Clipboard", "Console logs successfully copied to clipboard.")

    def save_console_log(self):
        path = filedialog.asksaveasfilename(
            parent=self, defaultextension=".txt",
            filetypes=[("Text Files", "*.txt"), ("All Files", "*.*")],
            title="Save Console Log"
        )
        if path:
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(self.console.get("1.0", "end"))
                messagebox.showinfo("Log Exported", f"Successfully exported console log to:\n{path}")
            except Exception as e:
                messagebox.showerror("Error", f"Failed to save log file: {str(e)}")

    def append_to_console(self, text, tag=None):
        self.console.configure(state="normal")
        if tag:
            self.console.insert("end", text, tag)
        else:
            # Parse line by line to add beautiful colored styles
            lines = text.split("\n")
            for idx, line in enumerate(lines):
                suffix = "\n" if idx < len(lines) - 1 else ""
                
                stripped = line.strip()
                if not stripped:
                    self.console.insert("end", line + suffix)
                elif line.startswith("ERROR") or "ERROR" in line or "failed" in line.lower():
                    self.console.insert("end", line + suffix, "error")
                elif "warning" in line.lower() or "mismatched" in line.lower():
                    self.console.insert("end", line + suffix, "warning")
                elif "----------------------------------" in line or line.startswith("   ROBOCOPY"):
                    self.console.insert("end", line + suffix, "stats")
                elif line.startswith("   Speed :") or line.startswith("   Total    Copied"):
                    self.console.insert("end", line + suffix, "header")
                elif line.startswith("   Files :") or line.startswith("    Dirs :"):
                    self.console.insert("end", line + suffix, "header")
                elif "*DIR" in line:
                    self.console.insert("end", line + suffix, "dir")
                elif "New File" in line or "Newer" in line or "Older" in line or "copied" in line:
                    self.console.insert("end", line + suffix, "file")
                else:
                    self.console.insert("end", line + suffix)
                    
        self.console.configure(state="disabled")
        if self.auto_scroll_var.get():
            self.console.see("end")


if __name__ == "__main__":
    app = RobocopyApp()
    app.mainloop()
