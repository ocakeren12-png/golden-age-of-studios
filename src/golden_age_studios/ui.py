from __future__ import annotations

import queue
import shutil
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .duration import parse_duration
from .models import Project, ProductionSpec
from .ollama import OllamaClient, OllamaError
from .planner import PlanningError, ProductionPlanner
from .project_store import ProjectStore
from .settings import AppSettings, SettingsStore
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
        self.settings_store = SettingsStore()
        self.settings = self.settings_store.load()
        self.events: queue.Queue[tuple[str, str, str]] = queue.Queue()
        self.current_project: Project | None = None
        self.screenplay_path = tk.StringVar()
        self.reference_paths: list[str] = []
        self._configure_theme()
        self._build_shell()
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
            ("Dashboard", self.show_dashboard),
            ("New Production", self.show_new_production),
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

        self._label(form, "Complete production prompt")
        self.prompt_text = tk.Text(
            form,
            height=9,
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

        files = tk.Frame(form, bg=COLORS["background"])
        files.pack(fill="x", pady=(0, 12))
        screenplay = tk.Button(
            files,
            text="Choose screenplay",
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

    def _start_production(self) -> None:
        try:
            prompt = self.prompt_text.get("1.0", "end").strip()
            spec = ProductionSpec(
                prompt=prompt,
                duration_seconds=parse_duration(self.duration_entry.get()),
                production_type=self.type_box.get(),
                visual_style=self.style_entry.get().strip(),
                screenplay_path=self.screenplay_path.get(),
                reference_images=self.reference_paths.copy(),
            )
            project = Project.create(self.title_entry.get(), spec)
            self.store.create(project)
        except (OSError, ValueError) as error:
            messagebox.showerror("Production not started", str(error), parent=self.root)
            return
        self.current_project = project
        self.show_project_progress(project)
        threading.Thread(target=self._plan_project, args=(project,), daemon=True).start()

    def _plan_project(self, project: Project) -> None:
        try:
            client = OllamaClient(self.settings.ollama_url)
            models = client.list_models()
            selected_model = self.settings.ollama_model
            if not selected_model:
                raise OllamaError(
                    "Choose an installed Ollama model in Settings before starting production."
                )
            if selected_model not in models:
                raise OllamaError(
                    f"Model '{selected_model}' is not installed. Install it with Ollama or "
                    "choose another model in Settings."
                )
            project.state = "planning"
            self.store.save(project)
            plan = ProductionPlanner(client, selected_model).create_plan(project.spec)
            project.plan = plan
            project.state = "planned"
            project.error = ""
            self.store.save(project)
            providers = discover_video_providers()
            if not providers:
                project.error = (
                    "Planning is saved. No compatible video-generation provider is installed, "
                    "so footage was not generated and this production is not complete."
                )
                self.store.save(project)
                self.events.put(("planned", project.project_id, project.error))
                return
            project.error = (
                "A provider plugin is available, but this build does not yet include a verified "
                "render-and-export pipeline. No footage was generated."
            )
            self.store.save(project)
            self.events.put(("planned", project.project_id, project.error))
        except (OllamaError, PlanningError, VideoProviderError, OSError, ValueError) as error:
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
        self._action_button(
            self.content, "OPEN PROJECT LIBRARY", self.show_projects
        ).pack(anchor="w", padx=36, pady=(0, 20))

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
                    f"Location: {scene.location or 'Not specified'}\n\n",
                )
        if project.error:
            self.progress_details.insert("end", f"Production notice\n{project.error}\n")
        self.progress_details.configure(state="disabled")

    def show_projects(self) -> None:
        self._clear()
        self._page_heading("Projects", "Saved locally; draft requests can be opened and retried.")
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
            if project.state == "draft":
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

    def _retry_project(self, project: Project) -> None:
        self.current_project = project
        self.show_project_progress(project)
        threading.Thread(target=self._plan_project, args=(project,), daemon=True).start()

    def show_settings(self) -> None:
        self._clear()
        self._page_heading(
            "Settings",
            "Ollama is the local planning backend. It does not generate video.",
        )
        self.ollama_url_entry = self._entry(
            self.content, "Ollama URL", self.settings.ollama_url
        )
        self.ollama_model_entry = self._entry(
            self.content, "Installed Ollama model name", self.settings.ollama_model
        )
        row = tk.Frame(self.content, bg=COLORS["background"])
        row.pack(anchor="w", padx=36, pady=8)
        self._action_button(row, "SAVE SETTINGS", self._save_settings).pack(side="left")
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

    def _save_settings(self) -> None:
        settings = AppSettings(
            ollama_url=self.ollama_url_entry.get().strip().rstrip("/"),
            ollama_model=self.ollama_model_entry.get().strip(),
        )
        if not settings.ollama_url.startswith(("http://", "https://")):
            messagebox.showerror(
                "Invalid Ollama URL", "Use an http:// or https:// URL.", parent=self.root
            )
            return
        try:
            self.settings_store.save(settings)
        except OSError as error:
            messagebox.showerror("Settings not saved", str(error), parent=self.root)
            return
        self.settings = settings
        self.settings_status.configure(text="Settings saved.")

    def _check_ollama(self) -> None:
        self.settings_status.configure(text="Checking Ollama…", fg=COLORS["gold"])
        base_url = self.ollama_url_entry.get().strip()
        threading.Thread(
            target=self._check_ollama_worker, args=(base_url,), daemon=True
        ).start()

    def _check_ollama_worker(self, base_url: str) -> None:
        try:
            models = OllamaClient(base_url).list_models()
            detail = "Installed models: " + (", ".join(models) if models else "none")
            self.events.put(("ollama", "", detail))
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
