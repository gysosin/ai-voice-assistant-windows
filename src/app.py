import os
import threading
import tkinter as tk
from tkinter import scrolledtext, messagebox
from tkinter import ttk
import re
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

from .perplexity_client import PerplexityClient
from .settings import AppSettings
from .actions import open_app
from .actions import open_path
from . import app_index


APP_TITLE = "Perplexity Chat (Windows)"


class ChatApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("800x600")
        self.minsize(640, 480)

        # State
        self.messages = []  # list of {role, content}
        self.client = None
        self.settings = AppSettings.load()
        self.index_count = 0
        self.pending_action: Optional[Dict[str, Any]] = None

        self._build_ui()
        self._init_client()
        self._init_indexer()
        self._append_system_note(
            "Welcome! Type a message and press Enter or Send."
        )

    def _build_ui(self) -> None:
        # Menu bar with Settings
        menubar = tk.Menu(self)
        settings_menu = tk.Menu(menubar, tearoff=0)
        settings_menu.add_command(label="Preferences...", command=self._open_settings)
        settings_menu.add_command(label="Refresh Apps Index", command=self._refresh_index_async)
        menubar.add_cascade(label="Settings", menu=settings_menu)
        self.config(menu=menubar)

        # Conversation area
        self.chat_area = scrolledtext.ScrolledText(self, wrap=tk.WORD, state=tk.DISABLED)
        self.chat_area.pack(fill=tk.BOTH, expand=True, padx=10, pady=(10, 5))

        # Input frame
        input_frame = tk.Frame(self)
        input_frame.pack(fill=tk.X, padx=10, pady=(0, 10))

        self.input_var = tk.StringVar()
        self.input_entry = tk.Entry(input_frame, textvariable=self.input_var)
        self.input_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.input_entry.bind("<Return>", self._on_send)

        self.send_btn = tk.Button(input_frame, text="Send", command=self._on_send)
        self.send_btn.pack(side=tk.LEFT, padx=(8, 0))

        # Status bar
        self.status_var = tk.StringVar(value="Ready")
        status_bar = tk.Label(
            self, textvariable=self.status_var, bd=1, relief=tk.SUNKEN, anchor=tk.W
        )
        status_bar.pack(side=tk.BOTTOM, fill=tk.X)

    def _init_client(self) -> None:
        load_dotenv(override=False)
        try:
            self.client = PerplexityClient(
                api_key=self.settings.api_key,
                model=self.settings.model,
            )
        except Exception as e:
            messagebox.showerror("Configuration Error", str(e))
            self.status_var.set("Missing PERPLEXITY_API_KEY. Set it in Settings.")

    def _init_indexer(self) -> None:
        # Start a background refresh on launch
        self._refresh_index_async()

    def _refresh_index_async(self) -> None:
        def work() -> None:
            try:
                n = app_index.refresh_index()
                total = app_index.all_count()
                self.index_count = total
                self.after(0, lambda: self._append_system_note(f"Indexed {n} apps (total {total})."))
            except Exception as e:
                self.after(0, lambda: self._append_system_note(f"Index error: {e}"))
        threading.Thread(target=work, daemon=True).start()

    def _append_text(self, prefix: str, text: str) -> None:
        self.chat_area.configure(state=tk.NORMAL)
        self.chat_area.insert(tk.END, f"{prefix}{text}\n\n")
        self.chat_area.configure(state=tk.DISABLED)
        self.chat_area.see(tk.END)

    def _append_user(self, text: str) -> None:
        self._append_text("You: ", text)

    def _append_assistant(self, text: str) -> None:
        self._append_text("Assistant: ", text)

    def _append_system_note(self, text: str) -> None:
        self._append_text("[Note] ", text)

    def _on_send(self, event=None) -> None:  # type: ignore[override]
        text = self.input_var.get().strip()
        if not text:
            return
        # Update UI immediately
        self._append_user(text)
        self.input_var.set("")

        # If we are awaiting confirmation, handle that first.
        if self.pending_action and self._handle_confirmation_response(text):
            return

        # Try local action routing first (e.g., "open chrome").
        if self._maybe_handle_local_command(text):
            return

        # If phrasing is ambiguous, try an AI-based classifier asynchronously.
        if self._maybe_handle_ai_intent_async(text):
            return

        if not self.client:
            messagebox.showwarning("Not Ready", "API client not initialized.")
            return

        self._set_busy(True)

        # Append to message history
        self.messages.append({"role": "user", "content": text})

        # Run network call in a background thread
        thread = threading.Thread(target=self._send_and_render, daemon=True)
        thread.start()

    def _set_busy(self, busy: bool) -> None:
        if busy:
            self.status_var.set("Thinking...")
            self.send_btn.configure(state=tk.DISABLED)
            self.input_entry.configure(state=tk.DISABLED)
        else:
            self.status_var.set("Ready")
            self.send_btn.configure(state=tk.NORMAL)
            self.input_entry.configure(state=tk.NORMAL)
            self.input_entry.focus_set()

    def _send_and_render(self) -> None:
        try:
            response = self.client.chat(
                self.messages,
                temperature=self.settings.temperature,
                max_tokens=self.settings.max_tokens,
                system_prompt=self.settings.system_prompt or None,
            )
            assistant_text = self.client.extract_text(response)
            self.messages.append({"role": "assistant", "content": assistant_text})
            self.after(0, lambda: self._append_assistant(assistant_text))
        except Exception as e:
            self.after(0, lambda: self._append_system_note(f"Error: {e}"))
        finally:
            self.after(0, lambda: self._set_busy(False))

    def _maybe_handle_local_command(self, text: str) -> bool:
        """Very simple intent parser for local actions.

        Currently supports: open/launch/start <app>
        Apps supported: chrome, edge, notepad
        """
        m = re.match(r"^\s*(open|launch|start)\s+(.+?)\s*$", text, flags=re.IGNORECASE)
        if not m:
            return False
        app_raw = m.group(2).lower().strip()

        # Normalize synonyms
        synonyms = {
            "google chrome": "chrome",
            "chrome": "chrome",
            "microsoft edge": "edge",
            "edge": "edge",
            "notepad": "notepad",
        }
        app_key = synonyms.get(app_raw, app_raw)

        # Look up from index first; fallback to small whitelist if not found
        best = app_index.search_best(app_key)
        if best:
            _, _, disp, path = best
            ok, msg = open_path(path)
            self._append_system_note(msg)
            return True
        # No exact DB match: offer suggestions instead of failing immediately
        suggestions = app_index.suggest(app_key, limit=3)
        if suggestions:
            self._prompt_confirmation_from_suggestions(suggestions, original_query=app_key)
            return True
        # Fallback to small whitelist
        ok, msg = open_app(app_key)
        self._append_system_note(msg)
        return True

    def _maybe_handle_ai_intent_async(self, text: str) -> bool:
        if not self.client:
            return False

        def work() -> None:
            try:
                system = (
                    "You are a classifier. Decide if the user wants to open a Windows application.\n"
                    "Return ONLY JSON with keys: intent ('open_app' or 'chat'), app (string name or empty)."
                )
                user = f"Message: {text}"
                resp = self.client.chat(
                    messages=[{"role": "user", "content": user}],
                    temperature=0,
                    system_prompt=system,
                    max_tokens=100,
                )
                out = self.client.extract_text(resp)

                # Be robust to code fences or extra text: extract first JSON object
                import json as _json, re as _re

                def _extract_json(s: str):
                    s = s.strip()
                    # Strip code fences
                    s = _re.sub(r"^```(?:json)?|```$", "", s, flags=_re.IGNORECASE | _re.MULTILINE).strip()
                    # Find first {...}
                    m = _re.search(r"\{.*\}", s, flags=_re.DOTALL)
                    return _json.loads(m.group(0)) if m else _json.loads(s)

                data = _extract_json(out)
                if isinstance(data, dict) and data.get("intent") == "open_app":
                    app_name = str(data.get("app") or "").strip()
                    if app_name:
                        best = app_index.search_best(app_name)
                        if best:
                            _, _, disp, path = best
                            ok, msg = open_path(path)
                            self.after(0, lambda: self._append_system_note(msg))
                            return
                        # Offer suggestions if DB and whitelist fail
                        suggestions = app_index.suggest(app_name, limit=3)
                        if suggestions:
                            self.after(0, lambda s=suggestions: self._prompt_confirmation_from_suggestions(s, original_query=app_name))
                            return
                        ok, msg = open_app(app_name)
                        self.after(0, lambda: self._append_system_note(msg))
                        return
                # Not an open intent: fall back to normal chat
                self.messages.append({"role": "user", "content": text})
                self.after(0, lambda: self._set_busy(True))
                self._send_and_render()
            except Exception:
                # On error, just do normal chat
                self.messages.append({"role": "user", "content": text})
                self.after(0, lambda: self._set_busy(True))
                self._send_and_render()

        threading.Thread(target=work, daemon=True).start()
        return True

    def _prompt_confirmation_from_suggestions(
        self, suggestions: List[tuple], original_query: str
    ) -> None:
        names = [s[2] for s in suggestions]
        lines = [
            "Did you mean one of these? Reply yes/no, or 1-3 to choose:",
        ]
        for i, n in enumerate(names, start=1):
            lines.append(f"  {i}. {n}")
        self._append_system_note("\n".join(lines))
        # Save pending action state
        self.pending_action = {
            "type": "open_suggestions",
            "suggestions": [
                {"id": s[0], "name": s[1], "display_name": s[2], "path": s[3]} for s in suggestions
            ],
            "original": original_query,
        }

    def _handle_confirmation_response(self, text: str) -> bool:
        action = self.pending_action
        if not action:
            return False
        t = text.strip().lower()
        if action.get("type") == "open_suggestions":
            suggs: List[Dict[str, str]] = action.get("suggestions", [])
            # Accept yes/y/open for first suggestion
            if t in {"yes", "y", "open", "ok", "sure"}:
                choice = 0
            elif t in {"no", "n", "cancel"}:
                self._append_system_note("Canceled.")
                self.pending_action = None
                return True
            elif t.isdigit():
                idx = int(t) - 1
                if 0 <= idx < len(suggs):
                    choice = idx
                else:
                    self._append_system_note("Please reply 1-3, yes, or no.")
                    return True
            else:
                # If user typed a name, try search again quickly
                best = app_index.search_best(t)
                if best:
                    _, _, disp, path = best
                    ok, msg = open_path(path)
                    self._append_system_note(msg)
                    self.pending_action = None
                    return True
                # Or prompt again
                self._append_system_note("Please reply yes/no or a number like 1.")
                return True

            chosen = suggs[choice]
            ok, msg = open_path(chosen["path"])  # type: ignore[index]
            self._append_system_note(msg)
            self.pending_action = None
            return True
        return False

    def _open_settings(self) -> None:
        dlg = tk.Toplevel(self)
        dlg.title("Preferences")
        dlg.transient(self)
        dlg.grab_set()
        dlg.geometry("560x420")

        frm = ttk.Frame(dlg, padding=10)
        frm.pack(fill=tk.BOTH, expand=True)

        # API Key
        ttk.Label(frm, text="Perplexity API Key").grid(row=0, column=0, sticky=tk.W)
        api_var = tk.StringVar(value=self.settings.api_key or "")
        api_entry = ttk.Entry(frm, textvariable=api_var, show="*")
        api_entry.grid(row=0, column=1, sticky=tk.EW, padx=(8, 0))

        show_var = tk.BooleanVar(value=False)

        def _toggle_show() -> None:
            api_entry.configure(show="" if show_var.get() else "*")

        ttk.Checkbutton(frm, text="Show", variable=show_var, command=_toggle_show).grid(
            row=0, column=2, sticky=tk.W, padx=(8, 0)
        )

        # Model
        ttk.Label(frm, text="Model").grid(row=1, column=0, sticky=tk.W, pady=(8, 0))
        model_var = tk.StringVar(value=self.settings.model)
        model_entry = ttk.Entry(frm, textvariable=model_var)
        model_entry.grid(row=1, column=1, columnspan=2, sticky=tk.EW, padx=(8, 0), pady=(8, 0))

        # Temperature
        ttk.Label(frm, text="Temperature (0.0 - 1.0)").grid(row=2, column=0, sticky=tk.W, pady=(8, 0))
        temp_var = tk.StringVar(value=str(self.settings.temperature))
        temp_entry = ttk.Entry(frm, textvariable=temp_var)
        temp_entry.grid(row=2, column=1, columnspan=2, sticky=tk.EW, padx=(8, 0), pady=(8, 0))

        # Max tokens
        ttk.Label(frm, text="Max Tokens (optional)").grid(row=3, column=0, sticky=tk.W, pady=(8, 0))
        max_var = tk.StringVar(
            value="" if self.settings.max_tokens is None else str(self.settings.max_tokens)
        )
        max_entry = ttk.Entry(frm, textvariable=max_var)
        max_entry.grid(row=3, column=1, columnspan=2, sticky=tk.EW, padx=(8, 0), pady=(8, 0))

        # System prompt
        ttk.Label(frm, text="System Prompt").grid(row=4, column=0, sticky=tk.W, pady=(8, 0))
        sys_txt = scrolledtext.ScrolledText(frm, height=6, wrap=tk.WORD)
        sys_txt.grid(row=4, column=1, columnspan=2, sticky=tk.NSEW, padx=(8, 0), pady=(8, 0))
        sys_txt.insert("1.0", self.settings.system_prompt)

        # Buttons
        btns = ttk.Frame(frm)
        btns.grid(row=5, column=0, columnspan=3, sticky=tk.E, pady=(12, 0))

        def _on_cancel() -> None:
            dlg.destroy()

        def _on_save() -> None:
            api_key = api_var.get().strip() or None
            model = model_var.get().strip() or "llama-3.1-mini"
            try:
                temperature = (
                    float(temp_var.get().strip()) if temp_var.get().strip() else 0.2
                )
            except ValueError:
                messagebox.showerror(
                    "Invalid Input", "Temperature must be a number between 0.0 and 1.0"
                )
                return
            if not (0.0 <= temperature <= 1.0):
                messagebox.showerror(
                    "Invalid Input", "Temperature must be between 0.0 and 1.0"
                )
                return
            max_tokens_str = max_var.get().strip()
            if max_tokens_str:
                try:
                    max_tokens = int(max_tokens_str)
                except ValueError:
                    messagebox.showerror(
                        "Invalid Input", "Max tokens must be an integer or blank"
                    )
                    return
            else:
                max_tokens = None
            system_prompt = sys_txt.get("1.0", tk.END).strip()

            self.settings.api_key = api_key
            self.settings.model = model
            self.settings.temperature = temperature
            self.settings.max_tokens = max_tokens
            self.settings.system_prompt = system_prompt
            try:
                self.settings.save()
            except Exception as e:
                messagebox.showerror("Save Error", f"Could not save settings: {e}")
                return
            try:
                self.client = PerplexityClient(api_key=api_key, model=model)
                self.status_var.set("Settings saved. Ready")
            except Exception as e:
                messagebox.showerror("Configuration Error", str(e))
                self.status_var.set("Missing or invalid API key.")
            dlg.destroy()

        def _on_reset_env() -> None:
            env_settings = AppSettings.load(prefer_config=False)
            api_var.set(env_settings.api_key or "")
            model_var.set(env_settings.model)
            temp_var.set(str(env_settings.temperature))
            max_var.set("" if env_settings.max_tokens is None else str(env_settings.max_tokens))
            sys_txt.delete("1.0", tk.END)
            sys_txt.insert("1.0", env_settings.system_prompt)
            self.status_var.set("Loaded defaults from .env")

        ttk.Button(btns, text="Reset to .env", command=_on_reset_env).pack(side=tk.LEFT)
        ttk.Button(btns, text="Cancel", command=_on_cancel).pack(side=tk.RIGHT)
        ttk.Button(btns, text="Save", command=_on_save).pack(side=tk.RIGHT, padx=(8, 8))

        # Grid weights
        frm.columnconfigure(1, weight=1)
        frm.rowconfigure(4, weight=1)


def main() -> None:
    app = ChatApp()
    app.mainloop()


if __name__ == "__main__":
    main()
