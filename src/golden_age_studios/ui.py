from __future__ import annotations

import json
import queue
import shutil
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter import simpledialog

from .character_store import CharacterStore
from .comfyui_provider import ComfyUIProvider
from .ollama_manager import ensure_ollama, OllamaProvisionError, start_ollama
from .secret_store import SecretStore
from .duration import parse_duration
from .models import Project, ProductionSpec
from .ollama import CURATED_MODELS, OllamaClient, OllamaError, detect_hardware
from .planner import PlanningError, ProductionPlanner
from .project_store import ProjectStore
from .production import ProductionEngine, ProductionError
from .settings import AppSettings, SettingsStore
from .paths import user_data_directory
from .video_providers import VideoProviderError, discover_video_providers


COLORS = {
    "background": "#08090b",
    "surface": "#111318",
    "surface_raised": "#181b21",
    "border": "#2a2d32",
    "gold": "#ffd700",
    "gold_muted": "#d4af37",
    "text": "#f8fafc",
    "muted": "#9ca3af",
    "red": "#ff1a2e",
}


class StudiosApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("GOLDEN AGE OF STUDIOS")
        self.root.geometry("1240x820")
        self.root.minsize(1000, 680)
        self.root.configure(bg=COLORS["background"])
        icon_path = Path(__file__).resolve().parent.parent.parent / "assets" / "golden-age-of-studios-icon-256.png"
        if icon_path.exists():
            try:
                self.app_icon = tk.PhotoImage(file=str(icon_path))
                self.root.iconphoto(True, self.app_icon)
            except tk.TclError:
                self.app_icon = None
        else:
            self.app_icon = None

        self.store = ProjectStore()
        self.character_store = CharacterStore()
        self.secret_store = SecretStore()
        self.settings_store = SettingsStore()
        self.settings = self.settings_store.load()
        for saved_project in self.store.list_projects():
            if saved_project.state in ("planning", "planned", "generating", "assembling"):
                saved_project.state = "failed"
                saved_project.error = (
                    "Production was interrupted. Completed scenes are preserved; "
                    "retry to continue from the last checkpoint."
                )
                self.store.save(saved_project)
        self.events: queue.Queue[tuple[str, str, str]] = queue.Queue()
        self.current_project: Project | None = None
        self.screenplay_path = tk.StringVar()
        self.reference_paths: list[str] = []
        self._configure_theme()
        self._build_shell()
        if not self.settings.onboarding_complete:
            self.show_onboarding()
        else:
            self.show_dashboard()
        self.root.after(150, self._drain_events)

    def _configure_theme(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(
            "TCombobox",
            fieldbackground=COLORS["surface_raised"],
            background=COLORS["surface_raised"],
            foreground=COLORS["text"],
            arrowcolor=COLORS["gold"],
        )

    def _build_shell(self) -> None:
        shell = tk.Frame(self.root, bg=COLORS["background"])
        shell.pack(fill="both", expand=True)
        sidebar = tk.Frame(shell, bg=COLORS["surface"], width=235)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        brand = tk.Frame(sidebar, bg=COLORS["surface"])
        brand.pack(fill="x", padx=22, pady=(28, 30))
        logo_path = Path(__file__).resolve().parent.parent.parent / "assets" / "golden-age-of-studios-icon-256.png"
        if logo_path.exists():
            try:
                self.brand_logo = tk.PhotoImage(file=str(logo_path))
                self.brand_logo_display = self.brand_logo.subsample(2)
                tk.Label(
                    brand,
                    image=self.brand_logo_display,
                    bg=COLORS["surface"],
                ).pack(anchor="w", pady=(0, 10))
            except tk.TclError:
                self.brand_logo = None
        tk.Label(
            brand,
            text="GOLDEN AGE",
            bg=COLORS["surface"],
            fg=COLORS["gold"],
            font=("Georgia", 17, "bold"),
        ).pack(anchor="w")
        tk.Label(
            brand,
            text="OF STUDIOS",
            bg=COLORS["surface"],
            fg=COLORS["text"],
            font=("Georgia", 12, "bold"),
        ).pack(anchor="w", pady=(2, 0))
        tk.Label(
            brand,
            text="GOLDEN AGE INTERACTIVE",
            bg=COLORS["surface"],
            fg=COLORS["muted"],
            font=("Arial", 8, "bold"),
        ).pack(anchor="w", pady=(8, 0))

        self.content = tk.Frame(shell, bg=COLORS["background"])
        self.content.pack(side="right", fill="both", expand=True)
        for label, callback in (
            ("Home", self.show_dashboard),
            ("New Project", self.show_new_production),
            ("Movies", lambda: self.show_project_library("Film")),
            ("TV Series", lambda: self.show_project_library("Television")),
            ("Characters", self.show_characters),
            ("Assets", self.show_assets),
            ("Music Library", self.show_music_library),
            ("Production Queue", self.show_queue),
            ("Projects", self.show_projects),
            ("Settings", self.show_settings),
        ):
            self._nav_button(sidebar, label, callback)
        tk.Label(
            sidebar,
            text="BETA • LOCAL PLANNING",
            bg=COLORS["surface"],
            fg=COLORS["gold_muted"],
            font=("Arial", 8, "bold"),
        ).pack(side="bottom", anchor="w", padx=22, pady=20)

    def _nav_button(self, parent: tk.Widget, text: str, callback) -> None:
        button = tk.Button(
            parent,
            text=f"  {text}",
            command=callback,
            anchor="w",
            padx=14,
            pady=11,
            bg=COLORS["surface"],
            fg=COLORS["text"],
            activebackground=COLORS["surface_raised"],
            activeforeground=COLORS["gold"],
            relief="flat",
            bd=0,
            font=("Arial", 10),
            cursor="hand2",
        )
        button.pack(fill="x", padx=10, pady=2)

    def _clear(self) -> None:
        for child in self.content.winfo_children():
            child.destroy()

    def _page_heading(self, title: str, subtitle: str = "") -> None:
        tk.Label(
            self.content,
            text=title,
            bg=COLORS["background"],
            fg=COLORS["text"],
            font=("Georgia", 24, "bold"),
        ).pack(anchor="w", padx=36, pady=(32, 4))
        if subtitle:
            tk.Label(
                self.content,
                text=subtitle,
                bg=COLORS["background"],
                fg=COLORS["muted"],
                font=("Arial", 10),
            ).pack(anchor="w", padx=38, pady=(0, 18))

    def _card(self, parent: tk.Widget, title: str, text: str) -> tk.Frame:
        card = tk.Frame(
            parent,
            bg=COLORS["surface"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            padx=20,
            pady=18,
        )
        tk.Label(
            card,
            text=title,
            bg=COLORS["surface"],
            fg=COLORS["gold"],
            font=("Arial", 11, "bold"),
        ).pack(anchor="w")
        tk.Label(
            card,
            text=text,
            bg=COLORS["surface"],
            fg=COLORS["muted"],
            font=("Arial", 9),
            justify="left",
            wraplength=800,
        ).pack(anchor="w", pady=(8, 0))
        return card

    def show_onboarding(self) -> None:
        self._clear()
        self._page_heading("Welcome to Golden Age of Studios", "Set up your local AI production planner.")
        hardware = detect_hardware()
        memory_gb = hardware.memory_bytes / 1024**3
        card = self._card(
            self.content,
            "Local AI agent",
            "Ollama provides screenplay understanding and scene planning. "
            "Video, image, voice, and rendering providers are separate and must be connected explicitly.",
        )
        card.pack(fill="x", padx=36, pady=(8, 14))
        tk.Label(
            self.content,
            text=(
                f"Detected hardware: {hardware.system} {hardware.machine} · "
                f"{hardware.cpu_count} CPU threads · {memory_gb:.1f} GB RAM · "
                f"{'accelerator detected' if hardware.accelerated else 'CPU inference'}"
            ),
            bg=COLORS["background"],
            fg=COLORS["muted"],
            font=("Arial", 9),
        ).pack(anchor="w", padx=38)
        tk.Label(
            self.content,
            text="Choose a local planning model",
            bg=COLORS["background"],
            fg=COLORS["text"],
            font=("Arial", 9, "bold"),
        ).pack(anchor="w", padx=38, pady=(12, 0))
        self.onboarding_model = ttk.Combobox(
            self.content,
            values=tuple(model.name for model in CURATED_MODELS),
            state="readonly",
        )
        known_models = {model.name for model in CURATED_MODELS}
        selected_model = (
            self.settings.ollama_model
            if self.settings.ollama_model in known_models
            else "llama3.2:3b"
        )
        self.onboarding_model.set(selected_model)
        self.onboarding_model.pack(fill="x", padx=36, pady=(6, 12), ipady=5)
        self.onboarding_model.bind(
            "<<ComboboxSelected>>", self._update_model_requirements
        )
        self.onboarding_requirements = tk.Label(
            self.content,
            bg=COLORS["background"],
            fg=COLORS["muted"],
            font=("Arial", 9),
            justify="left",
            wraplength=800,
        )
        self.onboarding_requirements.pack(anchor="w", padx=38, pady=(0, 8))
        self._update_model_requirements()
        actions = tk.Frame(self.content, bg=COLORS["background"])
        actions.pack(anchor="w", padx=36, pady=8)
        self._action_button(actions, "CHECK & CONTINUE", self._finish_onboarding).pack(side="left")
        tk.Button(
            actions,
            text="OPEN OLLAMA WEBSITE",
            command=lambda: __import__("webbrowser").open("https://ollama.com/download"),
            bg=COLORS["surface_raised"],
            fg=COLORS["text"],
            relief="flat",
            padx=14,
            pady=11,
        ).pack(side="left", padx=10)
        self.onboarding_status = tk.Label(
            self.content,
            text="",
            bg=COLORS["background"],
            fg=COLORS["muted"],
            font=("Arial", 10),
        )
        self.onboarding_status.pack(anchor="w", padx=38, pady=12)

    def _finish_onboarding(self) -> None:
        model = self.onboarding_model.get()
        self.onboarding_status.configure(text="Checking Ollama and selected model…", fg=COLORS["gold"])
        threading.Thread(target=self._onboarding_worker, args=(model,), daemon=True).start()

    def _update_model_requirements(self, _event=None) -> None:
        selected = self.onboarding_model.get()
        model = next((item for item in CURATED_MODELS if item.name == selected), None)
        if not model:
            return
        available_gb = detect_hardware().memory_bytes / 1024**3
        recommendation = (
            "Meets the recommended memory."
            if available_gb >= model.recommended_ram_gb
            else (
                "Below the recommended memory; performance may be slow."
                if available_gb >= model.minimum_ram_gb
                else "Below the minimum memory; this model may not run reliably."
            )
        )
        self.onboarding_requirements.configure(
            text=(
                f"{model.description} · download about {model.download_gb:.1f} GB · "
                f"minimum {model.minimum_ram_gb} GB RAM · "
                f"recommended {model.recommended_ram_gb} GB RAM. {recommendation}"
            )
        )

    def _onboarding_worker(self, model: str) -> None:
        try:
            self.events.put(("onboarding_progress", "", "Preparing the local Ollama runtime…"))

            def report_runtime_progress(downloaded: int, total: int | None) -> None:
                if total:
                    percent = min(100, int(downloaded * 100 / total))
                    detail = f"Downloading Ollama runtime: {percent}%"
                else:
                    detail = f"Downloading Ollama runtime: {downloaded // 1_000_000} MB"
                self.events.put(("onboarding_progress", "", detail))

            try:
                executable = ensure_ollama(on_progress=report_runtime_progress)
            except OllamaProvisionError as error:
                raise OllamaError(str(error)) from error
            try:
                start_ollama(executable=executable)
            except OllamaProvisionError:
                if not executable:
                    raise
            client = OllamaClient(self.settings.ollama_url)
            if not client.is_installed(model):
                model_info = next(
                    (item for item in CURATED_MODELS if item.name == model),
                    None,
                )
                if model_info is None:
                    raise OllamaError(f"Model {model} is not in the curated model list.")
                required = int((model_info.download_gb + 0.75) * 1024**3)
                available = shutil.disk_usage(Path.home()).free
                if available < required:
                    raise OllamaError(
                        f"Not enough free disk space for {model}. "
                        f"It needs about {model_info.download_gb:.1f} GB plus "
                        "750 MB safety space."
                    )
                self.events.put(("onboarding_progress", "", f"Downloading {model}…"))

                def report_progress(item: dict) -> None:
                    status = str(item.get("status", "Downloading model"))
                    completed = item.get("completed")
                    total = item.get("total")
                    if isinstance(completed, int) and isinstance(total, int) and total > 0:
                        percent = min(100, int(completed * 100 / total))
                        status = f"{status}: {percent}% ({completed // 1_000_000}/{total // 1_000_000} MB)"
                    self.events.put(("onboarding_progress", "", status))

                client.pull_model(model, on_progress=report_progress)
            self.settings.ollama_model = model
            self.settings.onboarding_complete = True
            self.settings_store.save(self.settings)
            self.events.put(("onboarding", "", f"Ready with {model}."))
        except (OllamaError, OSError) as error:
            self.events.put(("onboarding_error", "", str(error)))

    def show_project_library(self, kind: str) -> None:
        self._clear()
        title = "Movies" if kind == "Film" else "TV Series"
        self._page_heading(title, "Locally saved productions.")
        projects = [
            project for project in self.store.list_projects()
            if (kind == "Film" and project.spec.production_type in ("Film", "Animation"))
            or (kind == "Television" and "Television" in project.spec.production_type)
        ]
        if not projects:
            self._card(self.content, f"No {title.lower()} yet", "Create a project to begin.").pack(
                fill="x", padx=36, pady=8
            )
            return
        for project in projects:
            card = self._card(
                self.content,
                project.title,
                f"{project.state.upper()} • {project.spec.duration_seconds // 60} minutes",
            )
            card.pack(fill="x", padx=36, pady=6)
            tk.Button(
                card,
                text="Open",
                command=lambda selected=project: self.show_project_progress(selected),
                bg=COLORS["surface_raised"],
                fg=COLORS["text"],
                relief="flat",
                padx=12,
                pady=6,
            ).pack(anchor="e")

    def show_characters(self) -> None:
        self._clear()
        self._page_heading("Characters", "Character reference data is attached to productions.")
        form = tk.Frame(self.content, bg=COLORS["background"])
        form.pack(fill="x", padx=36, pady=(4, 10))
        self.character_name = self._entry(form, "Character name", "")
        self._label(form, "Written description")
        self.character_description = tk.Text(
            form, height=5, bg=COLORS["surface_raised"], fg=COLORS["text"],
            insertbackground=COLORS["text"], relief="flat", wrap="word",
        )
        self.character_description.pack(fill="x", pady=(6, 10))
        self.character_references: list[str] = []
        tk.Button(
            form,
            text="Choose reference images",
            command=self._choose_character_references,
            bg=COLORS["surface_raised"],
            fg=COLORS["text"],
            relief="flat",
            padx=12,
            pady=8,
        ).pack(anchor="w")
        self._action_button(form, "SAVE CHARACTER", self._save_character).pack(anchor="w", pady=10)
        self.character_status = tk.Label(
            form, text="", bg=COLORS["background"], fg=COLORS["muted"]
        )
        self.character_status.pack(anchor="w")
        for character in self.character_store.list_characters():
            card = self._card(
                self.content,
                character["name"],
                f"{character['description']}\n"
                f"{len(character['reference_images'])} saved reference image(s)",
            )
            card.pack(fill="x", padx=36, pady=5)
            tk.Button(
                card,
                text="Delete",
                command=lambda selected=character: self._delete_character(selected),
                bg=COLORS["surface_raised"],
                fg=COLORS["red"],
                relief="flat",
                padx=10,
                pady=5,
            ).pack(anchor="e", pady=(8, 0))

    def _choose_character_references(self) -> None:
        self.character_references = list(filedialog.askopenfilenames(
            title="Select character references",
            filetypes=(("Images", "*.png *.jpg *.jpeg *.webp"), ("All files", "*")),
        ))
        self.character_status.configure(
            text=f"{len(self.character_references)} reference image(s) selected"
        )

    def _save_character(self) -> None:
        try:
            record = self.character_store.create(
                self.character_name.get(),
                self.character_description.get("1.0", "end"),
                self.character_references,
            )
            self.character_status.configure(
                text=f"Saved {record['name']} with local reference assets.",
                fg=COLORS["gold"],
            )
            self.show_characters()
        except (OSError, ValueError) as error:
            messagebox.showerror("Character not saved", str(error), parent=self.root)

    def _delete_character(self, character: dict) -> None:
        if not messagebox.askyesno(
            "Delete character",
            f"Delete {character['name']} and its local reference images?",
            parent=self.root,
        ):
            return
        try:
            self.character_store.delete(character["character_id"])
            self.show_characters()
        except (OSError, ValueError) as error:
            messagebox.showerror("Character not deleted", str(error), parent=self.root)

    def show_assets(self) -> None:
        self._clear()
        self._page_heading("Assets", "Generated scene media and reference files.")
        projects = self.store.list_projects()
        count = sum(len(project.generated_clips) for project in projects)
        self._card(
            self.content,
            "Asset library",
            f"{count} validated generated scene asset(s) are stored across {len(projects)} project(s). "
            "Open a scene file to preview it in your system media player.",
        ).pack(fill="x", padx=36, pady=8)
        for project in projects:
            for scene_id, clip_text in project.generated_clips.items():
                clip = Path(clip_text)
                if not clip.is_file():
                    self._card(
                        self.content,
                        f"{project.title} · {scene_id}",
                        f"Saved asset is missing: {clip}",
                    ).pack(fill="x", padx=36, pady=5)
                    continue
                size_mb = clip.stat().st_size / (1024 * 1024)
                card = self._card(
                    self.content,
                    f"{project.title} · {scene_id}",
                    f"{clip.name} · {size_mb:.1f} MB",
                )
                card.pack(fill="x", padx=36, pady=5)
                tk.Button(
                    card,
                    text="OPEN SCENE",
                    command=lambda asset=clip: self._open_media_asset(asset),
                    bg=COLORS["surface_raised"],
                    fg=COLORS["text"],
                    relief="flat",
                    padx=10,
                    pady=6,
                ).pack(anchor="e", pady=(8, 0))

    def _open_media_asset(self, path: Path) -> None:
        if not path.is_file():
            messagebox.showerror("Asset unavailable", f"Media file not found: {path}", parent=self.root)
            return
        if not webbrowser.open(path.resolve().as_uri()):
            messagebox.showerror(
                "Could not open asset",
                "No system application could open this media file.",
                parent=self.root,
            )

    def show_music_library(self) -> None:
        self._clear()
        self._page_heading("Music Library", "Licensed-music metadata and third-party provider connection.")
        from .audio_assets import CURATED_TRACKS
        for track in CURATED_TRACKS:
            self._card(
                self.content,
                track.name,
                f"{track.category.upper()} • {track.license}\n"
                f"{track.description}\nAttribution: {track.attribution}",
            ).pack(fill="x", padx=36, pady=5)

    def show_queue(self) -> None:
        self._clear()
        self._page_heading("Production Queue", "Persistent project states across application restarts.")
        projects = self.store.list_projects()
        if not projects:
            self._card(self.content, "Queue empty", "No productions have been created.").pack(
                fill="x", padx=36, pady=8
            )
            return
        for project in projects:
            card = self._card(
                self.content,
                project.title,
                f"{project.state.upper()} • {len(project.generated_clips)} completed scene(s)"
                + (f" • {project.error}" if project.error else ""),
            )
            card.pack(fill="x", padx=36, pady=5)
            controls = tk.Frame(card, bg=COLORS["surface"])
            controls.pack(anchor="e", pady=(8, 0))
            tk.Button(
                controls,
                text="Open details",
                command=lambda selected=project: self.show_project_progress(selected),
                bg=COLORS["surface_raised"],
                fg=COLORS["text"],
                relief="flat",
                padx=10,
                pady=5,
            ).pack(side="left", padx=3)
            if project.state in ("draft", "planning", "failed"):
                tk.Button(
                    controls,
                    text="Resume",
                    command=lambda selected=project: self._retry_project(selected),
                    bg=COLORS["surface_raised"],
                    fg=COLORS["gold"],
                    relief="flat",
                    padx=10,
                    pady=5,
                ).pack(side="left", padx=3)

    def show_dashboard(self) -> None:
        self._clear()
        self._page_heading(
            "Production workspace",
            "A persistent workspace for screenplay analysis and long-form production planning.",
        )
        recent = self.store.list_projects()
        planned = sum(project.state == "planned" for project in recent)
        ffmpeg_ready = bool(shutil.which("ffmpeg"))
        panel = self._card(
            self.content,
            "Production status",
            f"{len(recent)} saved projects  •  {planned} with a saved scene plan\n"
            f"FFmpeg export engine: {'ready' if ffmpeg_ready else 'missing'}\n"
            "Video generation is not enabled until a real provider integration is installed.",
        )
        panel.pack(fill="x", padx=36, pady=(6, 14))
        self._action_button(
            self.content, "NEW PRODUCTION", self.show_new_production
        ).pack(anchor="w", padx=36, pady=12)
        note = self._card(
            self.content,
            "What works in this build",
            "Projects and settings are saved locally. Ollama can analyze a prompt and screenplay "
            "into a scene plan with the exact requested runtime. No footage is fabricated or "
            "marked complete. A documented, installable video provider and media toolchain are "
            "still required to render productions.",
        )
        note.pack(fill="x", padx=36, pady=8)

    def show_new_production(self) -> None:
        self._clear()
        self._page_heading(
            "New production",
            "Describe the complete production once. Runtime is user-defined; no fixed duration cap.",
        )
        canvas = tk.Canvas(
            self.content,
            bg=COLORS["background"],
            highlightthickness=0,
        )
        scrollbar = ttk.Scrollbar(self.content, orient="vertical", command=canvas.yview)
        form = tk.Frame(canvas, bg=COLORS["background"])
        form.bind("<Configure>", lambda _: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=form, anchor="nw", width=850)
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True, padx=(36, 0), pady=(0, 20))
        scrollbar.pack(side="right", fill="y", padx=(0, 16))

        self.title_entry = self._entry(form, "Project title", "Untitled Production")
        row = tk.Frame(form, bg=COLORS["background"])
        row.pack(fill="x", pady=(4, 12))
        left = tk.Frame(row, bg=COLORS["background"])
        left.pack(side="left", fill="x", expand=True, padx=(0, 18))
        right = tk.Frame(row, bg=COLORS["background"])
        right.pack(side="left", fill="x", expand=True)
        self._label(left, "Production type")
        self.type_box = ttk.Combobox(
            left,
            values=("Film", "Television episode", "Television series", "Animation"),
            state="readonly",
        )
        self.type_box.set("Film")
        self.type_box.pack(fill="x", ipady=5, pady=(6, 0))
        self._label(right, "Runtime (minutes or HH:MM:SS)")
        self.duration_entry = tk.Entry(
            right,
            bg=COLORS["surface_raised"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            relief="flat",
            font=("Arial", 10),
        )
        self.duration_entry.insert(0, "5")
        self.duration_entry.pack(fill="x", ipady=8, pady=(6, 0))

        self.episode_frame = tk.Frame(form, bg=COLORS["background"])
        self.episode_frame.pack(fill="x", pady=(8, 12))
        self.episode_cards: list[dict[str, tk.Widget]] = []
        for index in range(8):
            self._add_episode_card(index + 1)
        self.add_episode_button = tk.Button(
            self.episode_frame,
            text="+",
            command=self._add_next_episode,
            bg=COLORS["gold"],
            fg="#000000",
            relief="flat",
            width=4,
            pady=6,
            font=("Arial", 12, "bold"),
        )
        self.add_episode_button.pack(anchor="w", pady=(8, 0))
        self.episode_frame.pack_forget()
        self.type_box.bind("<<ComboboxSelected>>", self._toggle_episode_editor)

        self._label(form, "Visual direction")
        self.style_entry = tk.Entry(
            form,
            bg=COLORS["surface_raised"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            relief="flat",
            font=("Arial", 10),
        )
        self.style_entry.insert(0, "Cinematic animation, expressive lighting, coherent art direction")
        self.style_entry.pack(fill="x", ipady=8, pady=(6, 12))
        quality_row = tk.Frame(form, bg=COLORS["background"])
        quality_row.pack(fill="x", pady=(0, 12))
        quality_left = tk.Frame(quality_row, bg=COLORS["background"])
        quality_left.pack(side="left", fill="x", expand=True, padx=(0, 12))
        quality_right = tk.Frame(quality_row, bg=COLORS["background"])
        quality_right.pack(side="left", fill="x", expand=True)
        self._label(quality_left, "Resolution")
        self.resolution_box = ttk.Combobox(
            quality_left,
            values=("3840x2160", "1920x1080", "1280x720"),
            state="readonly",
        )
        self.resolution_box.set("1920x1080")
        self.resolution_box.pack(fill="x", ipady=5)
        self._label(quality_right, "Frame rate")
        self.frame_rate_box = ttk.Combobox(
            quality_right,
            values=("24", "25", "30", "60"),
            state="readonly",
        )
        self.frame_rate_box.set("24")
        self.frame_rate_box.pack(fill="x", ipady=5)
        self._label(form, "Export format")
        self.export_format_box = ttk.Combobox(
            form,
            values=("MP4", "MOV", "MKV"),
            state="readonly",
        )
        self.export_format_box.set("MP4")
        self.export_format_box.pack(fill="x", ipady=5, pady=(6, 12))

        self.fan_film_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            form,
            text="Fan-film / derivative-universe project",
            variable=self.fan_film_var,
            bg=COLORS["background"],
            fg=COLORS["text"],
            selectcolor=COLORS["surface_raised"],
            activebackground=COLORS["background"],
            activeforeground=COLORS["gold"],
        ).pack(anchor="w", pady=(0, 12))

        self._label(form, "Additional production instructions (optional)")
        self.prompt_text = tk.Text(
            form,
            height=5,
            bg=COLORS["surface_raised"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            relief="flat",
            wrap="word",
            font=("Arial", 10),
            padx=10,
            pady=10,
        )
        self.prompt_text.pack(fill="x", pady=(6, 12))

        self._label(
            form,
            "Full screenplay (TV series use the screenplay editor on each episode card)",
        )
        self.screenplay_text = tk.Text(
            form,
            height=16,
            bg=COLORS["surface_raised"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            relief="flat",
            wrap="word",
            font=("Arial", 10),
            padx=10,
            pady=10,
        )
        self.screenplay_text.pack(fill="x", pady=(6, 12))

        files = tk.Frame(form, bg=COLORS["background"])
        files.pack(fill="x", pady=(0, 12))
        screenplay = tk.Button(
            files,
            text="Import screenplay into editor",
            command=self._choose_screenplay,
            bg=COLORS["surface_raised"],
            fg=COLORS["text"],
            relief="flat",
            padx=12,
            pady=8,
        )
        screenplay.pack(side="left")
        self.screenplay_label = tk.Label(
            files,
            textvariable=self.screenplay_path,
            bg=COLORS["background"],
            fg=COLORS["muted"],
            anchor="w",
            font=("Arial", 9),
        )
        self.screenplay_label.pack(side="left", padx=10)
        tk.Button(
            files,
            text="Choose reference images",
            command=self._choose_references,
            bg=COLORS["surface_raised"],
            fg=COLORS["text"],
            relief="flat",
            padx=12,
            pady=8,
        ).pack(side="right")
        self.references_label = tk.Label(
            form, text="No reference images selected", bg=COLORS["background"],
            fg=COLORS["muted"], font=("Arial", 9)
        )
        self.references_label.pack(anchor="w", pady=(0, 12))
        self._action_button(form, "START PRODUCTION", self._start_production).pack(
            anchor="w", pady=(4, 20)
        )

    def _entry(self, parent: tk.Widget, label: str, initial: str) -> tk.Entry:
        self._label(parent, label)
        entry = tk.Entry(
            parent,
            bg=COLORS["surface_raised"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            relief="flat",
            font=("Arial", 10),
        )
        entry.insert(0, initial)
        entry.pack(fill="x", ipady=8, pady=(6, 12))
        return entry

    @staticmethod
    def _label(parent: tk.Widget, text: str) -> None:
        tk.Label(
            parent,
            text=text,
            bg=COLORS["background"],
            fg=COLORS["text"],
            font=("Arial", 9, "bold"),
        ).pack(anchor="w")

    def _action_button(self, parent: tk.Widget, text: str, command) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=COLORS["gold"],
            fg="#000000",
            activebackground="#fff2a6",
            activeforeground="#000000",
            relief="flat",
            padx=20,
            pady=11,
            font=("Arial", 9, "bold"),
            cursor="hand2",
        )

    def _choose_screenplay(self) -> None:
        filename = filedialog.askopenfilename(
            title="Select screenplay",
            filetypes=(
                ("Screenplay and text files", "*.txt *.md *.fountain"),
                ("All files", "*"),
            ),
        )
        if filename:
            try:
                screenplay = Path(filename).read_text(encoding="utf-8")
            except (OSError, UnicodeError) as error:
                messagebox.showerror(
                    "Could not import screenplay",
                    str(error),
                    parent=self.root,
                )
                return
            self.screenplay_text.delete("1.0", "end")
            self.screenplay_text.insert("1.0", screenplay)
            self.screenplay_path.set(filename)

    def _choose_references(self) -> None:
        self.reference_paths = list(
            filedialog.askopenfilenames(
                title="Select character reference images",
                filetypes=(("Images", "*.png *.jpg *.jpeg *.webp"), ("All files", "*")),
            )
        )
        self.references_label.configure(
            text=f"{len(self.reference_paths)} reference image(s) selected"
        )

    def _toggle_episode_editor(self, _event=None) -> None:
        if self.type_box.get() == "Television series":
            self.episode_frame.pack(fill="x", pady=(8, 12))
        else:
            self.episode_frame.pack_forget()

    def _add_episode_card(self, number: int) -> None:
        card = tk.Frame(
            self.episode_frame,
            bg=COLORS["surface"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            padx=10,
            pady=8,
        )
        card.pack(fill="x", pady=4)
        heading = tk.Label(
            card,
            text=f"Episode {number}",
            bg=COLORS["surface"],
            fg=COLORS["gold"],
            font=("Arial", 9, "bold"),
        )
        heading.pack(anchor="w")
        title_label = tk.Label(
            card,
            text="Episode title",
            bg=COLORS["surface"],
            fg=COLORS["muted"],
            font=("Arial", 8),
        )
        title_label.pack(anchor="w")
        title = tk.Entry(
            card, bg=COLORS["surface_raised"], fg=COLORS["text"],
            insertbackground=COLORS["text"], relief="flat",
        )
        title.pack(fill="x", pady=(5, 4), ipady=5)
        tk.Label(
            card,
            text="Optional description",
            bg=COLORS["surface"],
            fg=COLORS["muted"],
            font=("Arial", 8),
        ).pack(anchor="w")
        description = tk.Entry(
            card, bg=COLORS["surface_raised"], fg=COLORS["text"],
            insertbackground=COLORS["text"], relief="flat",
        )
        description.pack(fill="x", pady=(0, 4), ipady=5)
        tk.Label(
            card,
            text="Character names (comma-separated; leave blank to allow all)",
            bg=COLORS["surface"],
            fg=COLORS["muted"],
            font=("Arial", 8),
        ).pack(anchor="w")
        characters = tk.Entry(
            card, bg=COLORS["surface_raised"], fg=COLORS["text"],
            insertbackground=COLORS["text"], relief="flat",
        )
        characters.pack(fill="x", pady=(0, 4), ipady=5)
        tk.Label(
            card,
            text="Runtime in minutes or HH:MM:SS",
            bg=COLORS["surface"],
            fg=COLORS["muted"],
            font=("Arial", 8),
        ).pack(anchor="w")
        runtime = tk.Entry(
            card, bg=COLORS["surface_raised"], fg=COLORS["text"],
            insertbackground=COLORS["text"], relief="flat",
        )
        runtime.insert(0, "45")
        runtime.pack(fill="x", pady=(0, 4), ipady=5)
        tk.Label(
            card,
            text="Full screenplay",
            bg=COLORS["surface"],
            fg=COLORS["muted"],
            font=("Arial", 8),
        ).pack(anchor="w")
        screenplay = tk.Text(
            card, height=5, bg=COLORS["surface_raised"], fg=COLORS["text"],
            insertbackground=COLORS["text"], relief="flat", wrap="word",
        )
        screenplay.pack(fill="x", pady=(0, 4))
        remove = tk.Button(
            card,
            text="Remove",
            command=lambda current=card: self._remove_episode_card(current),
            bg=COLORS["surface_raised"],
            fg=COLORS["muted"],
            relief="flat",
            padx=8,
            pady=4,
        )
        remove.pack(anchor="e")
        controls = tk.Frame(card, bg=COLORS["surface"])
        controls.pack(anchor="e", pady=(4, 0))
        tk.Button(
            controls,
            text="Up",
            command=lambda current=card: self._move_episode_card(current, -1),
            bg=COLORS["surface_raised"],
            fg=COLORS["text"],
            relief="flat",
            padx=8,
            pady=4,
        ).pack(side="left", padx=2)
        tk.Button(
            controls,
            text="Down",
            command=lambda current=card: self._move_episode_card(current, 1),
            bg=COLORS["surface_raised"],
            fg=COLORS["text"],
            relief="flat",
            padx=8,
            pady=4,
        ).pack(side="left", padx=2)
        self.episode_cards.append({
            "frame": card,
            "heading": heading,
            "title": title,
            "description": description,
            "characters": characters,
            "runtime": runtime,
            "screenplay": screenplay,
        })

    def _add_next_episode(self) -> None:
        number = len(self.episode_cards) + 1
        self._add_episode_card(number)

    def _remove_episode_card(self, frame: tk.Frame) -> None:
        for index, card in enumerate(self.episode_cards):
            if card["frame"] is frame:
                card["frame"].destroy()
                self.episode_cards.pop(index)
                self._renumber_episode_cards()
                return

    def _renumber_episode_cards(self) -> None:
        for index, card in enumerate(self.episode_cards, start=1):
            card["heading"].configure(text=f"Episode {index}")

    def _move_episode_card(self, frame: tk.Frame, offset: int) -> None:
        for index, card in enumerate(self.episode_cards):
            if card["frame"] is frame:
                target = index + offset
                if target < 0 or target >= len(self.episode_cards):
                    return
                self.episode_cards[index], self.episode_cards[target] = (
                    self.episode_cards[target],
                    self.episode_cards[index],
                )
                self._renumber_episode_cards()
                for ordered in self.episode_cards:
                    ordered["frame"].pack_forget()
                for ordered in self.episode_cards:
                    ordered["frame"].pack(fill="x", pady=4)
                self.add_episode_button.pack_forget()
                self.add_episode_button.pack(anchor="w", pady=(8, 0))
                return

    def _start_production(self) -> None:
        try:
            prompt = self.prompt_text.get("1.0", "end").strip()
            screenplay_text = self.screenplay_text.get("1.0", "end").strip()
            episodes: list[dict[str, object]] = []
            if self.type_box.get() == "Television series":
                episodes = []
                for card in self.episode_cards:
                    title = card["title"].get().strip()
                    description = card["description"].get().strip()
                    character_text = card["characters"].get().strip()
                    screenplay = card["screenplay"].get("1.0", "end").strip()
                    runtime_text = card["runtime"].get().strip()
                    if not title and not screenplay:
                        continue
                    episodes.append({
                        "title": title or f"Episode {len(episodes) + 1}",
                        "description": description,
                        "characters": [
                            name.strip()
                            for name in character_text.split(",")
                            if name.strip()
                        ],
                        "runtime_seconds": parse_duration(runtime_text),
                        "screenplay": screenplay,
                        "status": "draft",
                    })
                if not episodes:
                    raise ValueError("Add at least one populated television episode.")
                duration_seconds = sum(int(episode["runtime_seconds"]) for episode in episodes)
                prompt = prompt or f"Produce television series '{self.title_entry.get().strip()}'"
            else:
                duration_seconds = parse_duration(self.duration_entry.get())
                if not prompt and screenplay_text:
                    title = self.title_entry.get().strip() or "Untitled Production"
                    prompt = (
                        f"Faithfully produce the supplied screenplay for '{title}'. "
                        "Preserve its story, characters, scenes, dialogue, and ending."
                    )
                if not prompt and not screenplay_text:
                    raise ValueError(
                        "Enter a screenplay or additional production instructions."
                    )
            spec = ProductionSpec(
                prompt=prompt,
                duration_seconds=duration_seconds,
                production_type=self.type_box.get(),
                visual_style=self.style_entry.get().strip(),
                screenplay_path=self.screenplay_path.get(),
                screenplay_text=screenplay_text,
                reference_images=self.reference_paths.copy(),
                title=self.title_entry.get().strip(),
                episodes=episodes,
                characters=self.character_store.list_characters(),
                fan_film=bool(self.fan_film_var.get()),
                quality="Cinema",
                resolution=self.resolution_box.get(),
                frame_rate=int(self.frame_rate_box.get()),
            )
            project = Project.create(self.title_entry.get(), spec)
            project.checkpoint["export_format"] = self.export_format_box.get().lower()
            self.store.create(project)
        except (OSError, ValueError) as error:
            messagebox.showerror("Production not started", str(error), parent=self.root)
            return
        self.current_project = project
        self.show_project_progress(project)
        threading.Thread(target=self._plan_project, args=(project,), daemon=True).start()

    def _plan_project(self, project: Project) -> None:
        try:
            if project.plan is None:
                client = OllamaClient(self.settings.ollama_url)
                project.state = "planning"
                self.store.save(project)
                plan = ProductionPlanner(
                    client,
                    self.settings.ollama_model,
                ).create_plan(project.spec)
                project.plan = plan
            project.state = "planned"
            project.error = ""
            self.store.save(project)
            providers = discover_video_providers(
                provider_type=self.settings.provider_type,
                provider_url=self.settings.provider_url,
                workflow_path=self.settings.comfy_workflow_path,
            )
            target_name = {
                "local": "Local cinematic renderer",
                "comfyui": "ComfyUI (Local)",
                "remote": "OpenAI-compatible video provider",
            }.get(self.settings.provider_type, "Local cinematic renderer")
            provider_info = next(
                (item for item in providers if item.name == target_name),
                None,
            )
            if provider_info is None:
                raise VideoProviderError(
                    f"Selected production provider '{target_name}' is not available."
                )
            provider = provider_info.provider
            project.state = "generating"
            project.error = ""
            self.store.save(project)
            output = ProductionEngine(self.store).generate_and_export(
                project,
                provider,
                width=int(project.spec.resolution.split("x")[0]),
                height=int(project.spec.resolution.split("x")[1]),
                frame_rate=project.spec.frame_rate,
                output_format=str(project.checkpoint.get("export_format", "mp4")),
            )
            self.events.put(("planned", project.project_id, f"Completed export: {output}"))
        except (OllamaError, PlanningError, ProductionError, VideoProviderError, OSError, ValueError) as error:
            project.error = str(error)
            if project.state not in ("planned", "completed"):
                project.state = "draft"
            self.store.save(project)
            self.events.put(("error", project.project_id, str(error)))

    def show_project_progress(self, project: Project) -> None:
        self._clear()
        self._page_heading(project.title, f"Project ID: {project.project_id}")
        self.progress_status = tk.Label(
            self.content,
            text="Analyzing production request with Ollama…",
            bg=COLORS["background"],
            fg=COLORS["gold"],
            font=("Arial", 12, "bold"),
        )
        self.progress_status.pack(anchor="w", padx=38, pady=(10, 20))
        self.progress_details = tk.Text(
            self.content,
            height=18,
            bg=COLORS["surface"],
            fg=COLORS["text"],
            relief="flat",
            wrap="word",
            font=("Arial", 10),
            padx=14,
            pady=14,
        )
        self.progress_details.pack(fill="both", expand=True, padx=36, pady=(0, 18))
        self._render_project(project)
        if project.plan:
            self._action_button(
                self.content,
                "REGENERATE ONE SCENE",
                lambda selected=project: self._choose_scene_to_regenerate(selected),
            ).pack(anchor="w", padx=36, pady=(0, 10))
        self._action_button(
            self.content, "OPEN PROJECT LIBRARY", self.show_projects
        ).pack(anchor="w", padx=36, pady=(0, 20))

    def _choose_scene_to_regenerate(self, project: Project) -> None:
        if not project.plan:
            messagebox.showerror(
                "Scene unavailable",
                "This project does not have a production plan yet.",
                parent=self.root,
            )
            return
        scene_ids = [scene.scene_id for scene in project.plan.scenes]
        scene_id = simpledialog.askstring(
            "Regenerate scene",
            "Enter the scene ID to regenerate:\n" + "\n".join(scene_ids),
            parent=self.root,
        )
        if not scene_id:
            return
        if scene_id not in scene_ids:
            messagebox.showerror(
                "Unknown scene",
                f"{scene_id} is not part of this production plan.",
                parent=self.root,
            )
            return
        if not messagebox.askyesno(
            "Regenerate scene",
            f"Regenerate {scene_id}? Other completed scenes will be preserved.",
            parent=self.root,
        ):
            return
        project.generated_clips.pop(scene_id, None)
        project.scene_status[scene_id] = "pending"
        project.state = "draft"
        project.error = ""
        self.store.save(project)
        self.current_project = project
        self.show_project_progress(project)
        threading.Thread(target=self._plan_project, args=(project,), daemon=True).start()

    def _render_project(self, project: Project) -> None:
        if not hasattr(self, "progress_details") or not self.progress_details.winfo_exists():
            return
        self.progress_status.configure(
            text=f"Status: {project.state.upper()}",
            fg=COLORS["gold"] if project.state == "planned" else COLORS["red"],
        )
        self.progress_details.configure(state="normal")
        self.progress_details.delete("1.0", "end")
        if project.plan:
            self.progress_details.insert(
                "end",
                f"Plan summary\n{project.plan.summary}\n\n"
                f"Requested runtime: {project.spec.duration_seconds} seconds\n"
                f"Planned scenes: {len(project.plan.scenes)}\n"
                f"Planned runtime: {sum(scene.duration_seconds for scene in project.plan.scenes)} "
                "seconds\n\n",
            )
            for scene in project.plan.scenes:
                self.progress_details.insert(
                    "end",
                    f"{scene.scene_id}  •  {scene.duration_seconds}s\n"
                    f"{scene.description}\n"
                    f"Location: {scene.location or 'Not specified'}  •  "
                    f"Status: {project.scene_status.get(scene.scene_id, 'pending')}\n\n",
                )
        if project.error:
            self.progress_details.insert("end", f"Production notice\n{project.error}\n")
        self.progress_details.configure(state="disabled")

    def show_projects(self) -> None:
        self._clear()
        self._page_heading("Projects", "Saved locally; draft requests can be opened and retried.")
        tk.Button(
            self.content,
            text="IMPORT PROJECT",
            command=self._import_project,
            bg=COLORS["surface_raised"],
            fg=COLORS["text"],
            relief="flat",
            padx=12,
            pady=8,
        ).pack(anchor="e", padx=36, pady=(0, 8))
        projects = self.store.list_projects()
        if not projects:
            self._card(self.content, "No projects yet", "Create a new production to begin.").pack(
                fill="x", padx=36, pady=8
            )
            return
        for project in projects:
            card = self._card(
                self.content,
                project.title,
                f"{project.state.upper()}  •  {project.spec.duration_seconds} seconds  •  "
                f"{project.plan and len(project.plan.scenes) or 0} planned scenes",
            )
            card.pack(fill="x", padx=36, pady=6)
            tk.Button(
                card,
                text="Open details",
                command=lambda selected=project: self.show_project_progress(selected),
                bg=COLORS["surface_raised"],
                fg=COLORS["text"],
                relief="flat",
                padx=10,
                pady=6,
            ).pack(anchor="e", pady=(10, 0))
            if project.state in ("draft", "planning", "failed"):
                tk.Button(
                    card,
                    text="Retry planning",
                    command=lambda selected=project: self._retry_project(selected),
                    bg=COLORS["surface_raised"],
                    fg=COLORS["gold"],
                    relief="flat",
                    padx=10,
                    pady=6,
                ).pack(anchor="e", pady=(6, 0))
            action_row = tk.Frame(card, bg=COLORS["surface"])
            action_row.pack(anchor="e", pady=(6, 0))
            for label, callback in (
                ("Rename", lambda selected=project: self._rename_project(selected)),
                ("Duplicate", lambda selected=project: self._duplicate_project(selected)),
                ("Export", lambda selected=project: self._export_project(selected)),
                ("Delete", lambda selected=project: self._delete_project(selected)),
            ):
                tk.Button(
                    action_row,
                    text=label,
                    command=callback,
                    bg=COLORS["surface_raised"],
                    fg=COLORS["red"] if label == "Delete" else COLORS["text"],
                    relief="flat",
                    padx=8,
                    pady=5,
                ).pack(side="left", padx=3)

    def _retry_project(self, project: Project) -> None:
        self.current_project = project
        self.show_project_progress(project)
        threading.Thread(target=self._plan_project, args=(project,), daemon=True).start()

    def _import_project(self) -> None:
        source = filedialog.askopenfilename(
            title="Import project",
            filetypes=(("Golden Age project", "*.json"), ("JSON", "*.json")),
        )
        if not source:
            return
        try:
            data = __import__("json").loads(Path(source).read_text(encoding="utf-8"))
            project = Project.from_dict(data)
            project.project_id = str(__import__("uuid").uuid4())
            project.state = "draft" if project.state not in ("completed", "planned") else project.state
            self.store.create(project)
            self.show_projects()
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
            messagebox.showerror("Project not imported", str(error), parent=self.root)

    def _rename_project(self, project: Project) -> None:
        title = simpledialog.askstring(
            "Rename project",
            "Project title:",
            initialvalue=project.title,
            parent=self.root,
        )
        if not title or not title.strip():
            return
        project.title = title.strip()
        self.store.save(project)
        self.show_projects()

    def _duplicate_project(self, project: Project) -> None:
        duplicated = Project.create(
            f"{project.title} - Copy",
            ProductionSpec(
                **{
                    **project.spec.__dict__,
                }
            ),
        )
        if project.plan is not None:
            duplicated.plan = project.plan
        duplicated.state = "draft"
        duplicated.generated_clips = {}
        duplicated.error = "Duplicated project. Planning and scene generation can be restarted."
        duplicated.export_path = ""
        self.store.create(duplicated)
        self.show_projects()

    def _export_project(self, project: Project) -> None:
        destination = filedialog.asksaveasfilename(
            title="Export project",
            defaultextension=".json",
            filetypes=(("Golden Age project", "*.json"), ("JSON", "*.json")),
            initialfile=f"{project.title}.golden-age.json",
        )
        if not destination:
            return
        try:
            Path(destination).write_text(
                __import__("json").dumps(project.to_dict(), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            messagebox.showinfo("Project exported", destination, parent=self.root)
        except OSError as error:
            messagebox.showerror("Project not exported", str(error), parent=self.root)

    def _delete_project(self, project: Project) -> None:
        if not messagebox.askyesno(
            "Delete project",
            f"Delete '{project.title}', its project record, and its generated media?",
            parent=self.root,
        ):
            return
        try:
            self.store.delete(project.project_id)
            self.show_projects()
        except (OSError, ValueError) as error:
            messagebox.showerror("Project not deleted", str(error), parent=self.root)

    def show_settings(self) -> None:
        self._clear()
        self._page_heading(
            "Settings",
            "Ollama is the local planning backend. It does not generate video.",
        )
        self.ollama_url_entry = self._entry(
            self.content, "Ollama URL", self.settings.ollama_url
        )
        self._label(self.content, "Installed Ollama model")
        self.ollama_model_entry = ttk.Combobox(
            self.content,
            values=(self.settings.ollama_model,) if self.settings.ollama_model else (),
            state="readonly",
        )
        self.ollama_model_entry.set(self.settings.ollama_model)
        self.ollama_model_entry.pack(fill="x", padx=36, pady=(6, 12), ipady=5)
        self._label(self.content, "Video provider")
        self.provider_type_box = ttk.Combobox(
            self.content,
            values=("local", "comfyui", "remote"),
            state="readonly",
        )
        self.provider_type_box.set(self.settings.provider_type)
        self.provider_type_box.pack(fill="x", padx=36, pady=(6, 12), ipady=5)
        self.provider_url_entry = self._entry(
            self.content, "Provider URL (ComfyUI or OpenAI-compatible API)", self.settings.provider_url
        )
        self.workflow_path_entry = self._entry(
            self.content, "ComfyUI API workflow JSON", self.settings.comfy_workflow_path
        )
        tk.Button(
            self.content,
            text="CHOOSE WORKFLOW JSON",
            command=self._choose_workflow,
            bg=COLORS["surface_raised"],
            fg=COLORS["text"],
            relief="flat",
            padx=12,
            pady=7,
        ).pack(anchor="w", padx=36, pady=(0, 10))
        self.provider_key_entry = self._entry(
            self.content,
            "Remote provider API key (stored locally)",
            "",
        )
        self.provider_key_entry.configure(show="•")
        try:
            has_saved_key = bool(self.secret_store.get("remote_video_provider"))
        except ValueError as error:
            messagebox.showerror("Provider secrets unavailable", str(error), parent=self.root)
            has_saved_key = False
        self.saved_key_status = tk.Label(
            self.content,
            text="A remote provider key is saved." if has_saved_key else "No remote provider key is saved.",
            bg=COLORS["background"],
            fg=COLORS["muted"],
            font=("Arial", 9),
        )
        self.saved_key_status.pack(anchor="w", padx=38, pady=(0, 8))
        row = tk.Frame(self.content, bg=COLORS["background"])
        row.pack(anchor="w", padx=36, pady=8)
        self._action_button(row, "SAVE SETTINGS", self._save_settings).pack(side="left")
        tk.Button(
            row,
            text="REMOVE SAVED KEY",
            command=self._remove_provider_key,
            bg=COLORS["surface_raised"],
            fg=COLORS["red"],
            relief="flat",
            padx=12,
            pady=11,
        ).pack(side="left", padx=8)
        tk.Button(
            row,
            text="CHECK OLLAMA",
            command=self._check_ollama,
            bg=COLORS["surface_raised"],
            fg=COLORS["text"],
            relief="flat",
            padx=18,
            pady=11,
        ).pack(side="left", padx=10)
        self.settings_status = tk.Label(
            self.content,
            text="",
            bg=COLORS["background"],
            fg=COLORS["muted"],
            font=("Arial", 10),
        )
        self.settings_status.pack(anchor="w", padx=38, pady=10)
        data_directory = user_data_directory()
        volume_path = data_directory
        while not volume_path.exists() and volume_path != volume_path.parent:
            volume_path = volume_path.parent
        free_gb = shutil.disk_usage(volume_path).free / 1024**3
        storage_card = self._card(
            self.content,
            "Local storage",
            f"Projects, characters, and production assets are stored in:\n"
            f"{data_directory}\nFree space on this volume: {free_gb:.1f} GB",
        )
        storage_card.pack(fill="x", padx=36, pady=(8, 4))
        tk.Button(
            storage_card,
            text="OPEN DATA FOLDER",
            command=self._open_storage_folder,
            bg=COLORS["surface_raised"],
            fg=COLORS["text"],
            relief="flat",
            padx=10,
            pady=6,
        ).pack(anchor="e", pady=(8, 0))

    def _open_storage_folder(self) -> None:
        directory = user_data_directory()
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            messagebox.showerror("Storage unavailable", str(error), parent=self.root)
            return
        if not webbrowser.open(directory.as_uri()):
            messagebox.showerror(
                "Could not open storage folder",
                "No file manager could open the application data directory.",
                parent=self.root,
            )

    def _choose_workflow(self) -> None:
        filename = filedialog.askopenfilename(
            title="Select ComfyUI API workflow",
            filetypes=(("JSON workflow", "*.json"), ("All files", "*")),
        )
        if filename:
            self.workflow_path_entry.delete(0, "end")
            self.workflow_path_entry.insert(0, filename)

    def _save_settings(self) -> None:
        settings = AppSettings(
            ollama_url=self.ollama_url_entry.get().strip().rstrip("/"),
            ollama_model=self.ollama_model_entry.get().strip(),
            onboarding_complete=self.settings.onboarding_complete,
            provider_url=self.provider_url_entry.get().strip(),
            provider_type=self.provider_type_box.get(),
            comfy_workflow_path=self.workflow_path_entry.get().strip(),
            telemetry_enabled=False,
        )
        if not settings.ollama_url.startswith(("http://", "https://")):
            messagebox.showerror(
                "Invalid Ollama URL", "Use an http:// or https:// URL.", parent=self.root
            )
            return
        if settings.provider_type == "remote" and not settings.provider_url.startswith("https://"):
            messagebox.showerror(
                "Secure provider URL required",
                "Remote video providers must use HTTPS to protect API keys.",
                parent=self.root,
            )
            return
        if settings.provider_type == "comfyui" and not settings.provider_url.startswith(
            ("http://", "https://")
        ):
            messagebox.showerror(
                "Invalid ComfyUI URL",
                "Use an http:// or https:// ComfyUI address.",
                parent=self.root,
            )
            return
        try:
            self.settings_store.save(settings)
            provider_key = getattr(self, "provider_key_entry", None)
            if provider_key:
                key = provider_key.get().strip()
                if key:
                    self.secret_store.set("remote_video_provider", key)
        except (OSError, ValueError) as error:
            messagebox.showerror("Settings not saved", str(error), parent=self.root)
            return
        self.settings = settings
        self.settings_status.configure(text="Settings saved.")
        if hasattr(self, "saved_key_status"):
            self.saved_key_status.configure(
                text=(
                    "A remote provider key is saved."
                    if self.secret_store.get("remote_video_provider")
                    else "No remote provider key is saved."
                )
            )

    def _remove_provider_key(self) -> None:
        try:
            self.secret_store.delete("remote_video_provider")
            self.provider_key_entry.delete(0, "end")
        except (OSError, ValueError) as error:
            messagebox.showerror("Provider key not removed", str(error), parent=self.root)
            return
        self.saved_key_status.configure(text="No remote provider key is saved.")
        self.settings_status.configure(text="Remote provider key removed.")

    def _check_ollama(self) -> None:
        self.settings_status.configure(text="Checking Ollama…", fg=COLORS["gold"])
        base_url = self.ollama_url_entry.get().strip()
        threading.Thread(
            target=self._check_ollama_worker, args=(base_url,), daemon=True
        ).start()

    def _check_ollama_worker(self, base_url: str) -> None:
        try:
            models = OllamaClient(base_url).list_models()
            self.events.put(("ollama_models", "", json.dumps(models)))
        except OllamaError as error:
            self.events.put(("ollama_error", "", str(error)))

    def _drain_events(self) -> None:
        while True:
            try:
                event, project_id, detail = self.events.get_nowait()
            except queue.Empty:
                break
            if event in ("planned", "error"):
                try:
                    project = self.store.load(project_id)
                except (OSError, ValueError):
                    continue
                if self.current_project and self.current_project.project_id == project_id:
                    self._render_project(project)
            elif event in ("ollama", "ollama_error") and hasattr(self, "settings_status"):
                self.settings_status.configure(
                    text=detail,
                    fg=COLORS["gold"] if event == "ollama" else COLORS["red"],
                )
            elif event == "ollama_models" and hasattr(self, "settings_status"):
                models = json.loads(detail)
                selected = self.ollama_model_entry.get()
                options = list(models)
                if selected and selected not in options:
                    options.append(selected)
                self.ollama_model_entry.configure(values=options)
                self.ollama_model_entry.set(selected if selected in options else (options[0] if options else ""))
                self.settings_status.configure(
                    text="Installed models: " + (", ".join(models) if models else "none"),
                    fg=COLORS["gold"],
                )
            elif event in ("onboarding", "onboarding_error", "onboarding_progress") and hasattr(self, "onboarding_status"):
                self.onboarding_status.configure(
                    text=detail,
                    fg=(
                        COLORS["red"]
                        if event == "onboarding_error"
                        else COLORS["gold"]
                    ),
                )
                if event == "onboarding":
                    self.show_dashboard()
        self.root.after(150, self._drain_events)


def main() -> None:
    root = tk.Tk()
    try:
        StudiosApp(root)
    except (OSError, ValueError) as error:
        messagebox.showerror("GOLDEN AGE OF STUDIOS", str(error), parent=root)
        root.destroy()
        return
    root.mainloop()
