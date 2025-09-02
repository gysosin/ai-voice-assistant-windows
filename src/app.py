import os
import threading
import tkinter as tk
from tkinter import scrolledtext, messagebox
from tkinter import ttk
import re
import numpy as np
from typing import Any, Dict, List, Optional
import time

from dotenv import load_dotenv

from .perplexity_client import PerplexityClient
from .settings import AppSettings
from .actions import open_app
from .actions import open_path
from . import app_index
from .speech import SpeechRecognizer, SpeechConfig
from .speech import LocalWhisperTranscriber
from .voiceprint import compute_embedding as vp_compute
from .voiceprint import cosine_sim as vp_cosine
from .voiceprint import load_voiceprint as vp_load
from .voiceprint import save_voiceprint as vp_save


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
        self.speech: Optional[SpeechRecognizer] = None
        self._wake_thread: Optional[threading.Thread] = None
        self._wake_stop: bool = False
        self._voiceprint = vp_load()

        self._build_ui()
        self._init_client()
        self._init_indexer()
        self._init_wake_listener()
        self._append_system_note(
            "Welcome! Type a message and press Enter or Send."
        )

    def _build_ui(self) -> None:
        # Menu bar with Settings
        menubar = tk.Menu(self)
        settings_menu = tk.Menu(menubar, tearoff=0)
        settings_menu.add_command(label="Preferences...", command=self._open_settings)
        settings_menu.add_command(label="Refresh Apps Index", command=self._refresh_index_async)
        settings_menu.add_command(label="Train Wake Voice...", command=self._open_voice_training)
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

        self.mic_btn = tk.Button(input_frame, text="🎤", width=3, command=self._on_mic_toggle)
        self.mic_btn.pack(side=tk.LEFT, padx=(8, 0))
        try:
            self.mic_btn.configure(text="Mic")
        except Exception:
            pass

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

    # --- Speech ---
    def _ensure_speech(self) -> None:
        if self.speech is None:
            cfg = SpeechConfig(
                provider=self.settings.stt_provider,
                whisper_model=self.settings.whisper_model,
                whisper_compute_type=self.settings.whisper_compute_type,
                openai_api_key=os.getenv("OPENAI_API_KEY"),
            )
            self.speech = SpeechRecognizer(cfg)

    def _on_mic_toggle(self) -> None:
        try:
            self._ensure_speech()
            assert self.speech is not None
            if self.speech.recorder.is_recording():
                # Stop and transcribe in background
                self.mic_btn.configure(state=tk.DISABLED)
                self.status_var.set("Transcribing...")

                def work() -> None:
                    try:
                        text = self.speech.transcribe_stop()
                    except Exception as e:
                        self.after(0, lambda: self._append_system_note(f"STT error: {e}"))
                        self.after(0, lambda: self._reset_mic_idle())
                        return
                    if text:
                        self.after(0, lambda t=text: self._handle_transcript(t))
                    else:
                        self.after(0, lambda: self._append_system_note("(No speech detected)"))
                    self.after(0, lambda: self._reset_mic_idle())

                threading.Thread(target=work, daemon=True).start()
            else:
                # Start recording
                self.speech.start()
                self.mic_btn.configure(relief=tk.SUNKEN)
                self.status_var.set("Listening... click mic to stop")
        except Exception as e:
            self._append_system_note(f"Mic error: {e}")
            self._reset_mic_idle()

    def _reset_mic_idle(self) -> None:
        self.mic_btn.configure(state=tk.NORMAL, relief=tk.RAISED)
        self.status_var.set("Ready")

    def _handle_transcript(self, text: str) -> None:
        # Prefer AI intent path for voice input; falls back to normal chat
        heard = text.strip()
        if not heard:
            return
        # Show what we heard (concise)
        self._append_system_note(f"Heard: '{heard}'")

        # Try AI classifier first (async). It will route to open app or normal chat.
        if self._maybe_handle_ai_intent_async(heard):
            return

        # If no client available, fallback to local command, else put into input box
        if self._maybe_handle_local_command(heard):
            return

        # No AI and no local action: copy into input box so user can send/edit
        self.input_var.set(heard)

    # --- Wake listener ---
    def _init_wake_listener(self) -> None:
        self._stop_wake_listener()
        if getattr(self.settings, "wake_mode", "off") == "phrase":
            if getattr(self.settings, "wake_debug", False):
                self._append_system_note(
                    f"Wake: listening for '{self.settings.wake_phrase}' (debug on)."
                )
            else:
                self._append_system_note(
                    f"Wake: listening for '{self.settings.wake_phrase}'."
                )
            self._start_wake_listener()

    def _start_wake_listener(self) -> None:
        if self._wake_thread and self._wake_thread.is_alive():
            return
        self._wake_stop = False

        def loop() -> None:
            tiny = None
            phrase = (self.settings.wake_phrase or "hey sam").lower().strip()
            last_note = 0.0
            last_debug = 0.0
            while not self._wake_stop:
                try:
                    # Avoid conflict with manual recording
                    if self.speech and self.speech.recorder.is_recording():
                        time.sleep(0.3)
                        continue
                    # Lazy init speech and tiny wake transcriber
                    self._ensure_speech()
                    if tiny is None:
                        if getattr(self.settings, "wake_debug", False):
                            self.after(0, lambda: self._append_system_note("Wake: loading tiny.en model..."))
                        tiny = LocalWhisperTranscriber(model_name="tiny.en", compute_type="int8")
                        if getattr(self.settings, "wake_debug", False):
                            self.after(0, lambda: self._append_system_note("Wake: tiny.en model ready."))
                    # Capture short window
                    audio, sr = self.speech.record_seconds(1.2)
                    if audio.size == 0:
                        if getattr(self.settings, "wake_debug", False):
                            now = time.time()
                            if now - last_debug > 1.5:
                                self.after(0, lambda: self._append_system_note("Wake: captured 0 samples (silence or device issue)."))
                                last_debug = now
                        time.sleep(0.2)
                        continue
                    tx = tiny.transcribe(audio, sr).lower()
                    if not tx:
                        continue
                    if getattr(self.settings, "wake_debug", False):
                        now = time.time()
                        if now - last_debug > 1.5:
                            snippet = (tx[:80] + "...") if len(tx) > 80 else tx
                            self.after(0, lambda s=snippet: self._append_system_note(f"Wake heard: '{s}'"))
                            last_debug = now
                    # Simple phrase check
                    if phrase in tx or tx.startswith(phrase.split()[0]):
                        now = time.time()
                        if now - last_note > 2.0:
                            self.after(0, lambda: self._append_system_note(f"Heard '{self.settings.wake_phrase}'. Listening..."))
                            last_note = now
                        # If voice lock is enabled and we have a voiceprint, gate by similarity
                        if getattr(self.settings, "voice_lock_enabled", False) and self._voiceprint is not None:
                            try:
                                emb = vp_compute(audio, sr)
                                score = vp_cosine(emb, self._voiceprint)
                                threshold = float(getattr(self.settings, "voice_lock_threshold", 0.75))
                                if getattr(self.settings, "wake_debug", False):
                                    self.after(0, lambda s=score: self._append_system_note(f"Wake: voice match score={s:0.2f}"))
                                if score < threshold:
                                    self.after(0, lambda: self._append_system_note("Wake: voice did not match; ignoring."))
                                    time.sleep(0.3)
                                    continue
                            except Exception as e:
                                if getattr(self.settings, "wake_debug", False):
                                    self.after(0, lambda: self._append_system_note(f"Wake: voice match error: {e}"))
                        # Record command window
                        cmd_audio, sr2 = self.speech.record_seconds(4.0)
                        if cmd_audio.size:
                            try:
                                text = self.speech.transcribe_array(cmd_audio, sr2)
                            except Exception as e:
                                self.after(0, lambda: self._append_system_note(f"STT error: {e}"))
                                continue
                            if text:
                                self.after(0, lambda t=text: self._handle_transcript(t))
                            # Always indicate end of listening window
                            self.after(0, lambda: self._append_system_note("Stopped listening."))
                        else:
                            self.after(0, lambda: self._append_system_note("Listening window ended (no speech)."))
                    # Pace loop
                    time.sleep(0.1)
                except Exception as e:
                    if getattr(self.settings, "wake_debug", False):
                        self.after(0, lambda: self._append_system_note(f"Wake error: {e}"))
                    time.sleep(0.5)

        self._wake_thread = threading.Thread(target=loop, daemon=True)
        self._wake_thread.start()

    def _stop_wake_listener(self) -> None:
        self._wake_stop = True
        if self._wake_thread and self._wake_thread.is_alive():
            # Do not join to avoid blocking UI; thread is daemon
            pass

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

    def _open_voice_training(self) -> None:
        dlg = tk.Toplevel(self)
        dlg.title("Train Wake Voice")
        dlg.transient(self)
        dlg.grab_set()
        dlg.geometry("520x360")

        frm = ttk.Frame(dlg, padding=10)
        frm.pack(fill=tk.BOTH, expand=True)

        instructions = (
            "We will record a few short samples of you saying the wake phrase\n"
            f"'{getattr(self.settings, 'wake_phrase', 'hey sam')}'.\n"
            "Click 'Record Sample' and say the phrase clearly. Aim for 2 seconds."
        )
        ttk.Label(frm, text=instructions, justify=tk.LEFT).grid(row=0, column=0, columnspan=3, sticky=tk.W)

        count_var = tk.StringVar(value="Samples: 0/3")
        ttk.Label(frm, textvariable=count_var).grid(row=1, column=0, sticky=tk.W, pady=(8,0))

        samples: list[tuple] = []  # (audio, sr)

        def do_record():
            try:
                self._ensure_speech()
                # Pause wake listener to avoid device conflicts
                self._stop_wake_listener()
                audio, sr = self.speech.record_seconds(2.0)
                if audio.size == 0:
                    messagebox.showwarning("No audio", "Didn't capture audio. Try again.")
                    # Resume listener if applicable
                    self._init_wake_listener()
                    return
                samples.append((audio, sr))
                count_var.set(f"Samples: {len(samples)}/3")
                # Resume listener if applicable
                self._init_wake_listener()
            except Exception as e:
                messagebox.showerror("Record error", str(e))

        def do_reset():
            samples.clear()
            count_var.set("Samples: 0/3")

        def do_save():
            if len(samples) < 3:
                if not messagebox.askyesno("Few samples", "Fewer than 3 samples. Save anyway?"):
                    return
            try:
                embs = [vp_compute(a, sr) for a, sr in samples]
                if not embs:
                    messagebox.showwarning("No samples", "Please record at least one sample.")
                    return
                emb = np.mean(np.stack(embs, axis=0), axis=0)
                # Normalize and save
                from .voiceprint import _l2norm as _vp_norm  # type: ignore
                emb = _vp_norm(emb)
                vp_save(emb)
                self._voiceprint = emb
                messagebox.showinfo("Saved", "Voiceprint trained and saved.")
                dlg.destroy()
            except Exception as e:
                messagebox.showerror("Save error", str(e))

        ttk.Button(frm, text="Record Sample", command=do_record).grid(row=2, column=0, sticky=tk.W, pady=(8,0))
        ttk.Button(frm, text="Reset", command=do_reset).grid(row=2, column=1, sticky=tk.W, padx=(8,0), pady=(8,0))
        ttk.Button(frm, text="Save", command=do_save).grid(row=2, column=2, sticky=tk.E, pady=(8,0))

        frm.columnconfigure(0, weight=1)
        frm.columnconfigure(1, weight=1)
        frm.columnconfigure(2, weight=1)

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

        # Voice / Wake Controls (basic)
        voice_row = 6
        ttk.Separator(frm).grid(row=voice_row, column=0, columnspan=3, sticky=tk.EW, pady=(12, 8))
        ttk.Label(frm, text="Wake Mode (Off/Phrase)").grid(row=voice_row + 1, column=0, sticky=tk.W)
        wake_mode_var = tk.StringVar(value=getattr(self.settings, "wake_mode", "off"))
        wake_mode_entry = ttk.Entry(frm, textvariable=wake_mode_var)
        wake_mode_entry.grid(row=voice_row + 1, column=1, columnspan=2, sticky=tk.EW, padx=(8, 0))

        ttk.Label(frm, text="Wake Phrase").grid(row=voice_row + 2, column=0, sticky=tk.W, pady=(8, 0))
        wake_phrase_var = tk.StringVar(value=getattr(self.settings, "wake_phrase", "hey sam"))
        wake_phrase_entry = ttk.Entry(frm, textvariable=wake_phrase_var)
        wake_phrase_entry.grid(row=voice_row + 2, column=1, columnspan=2, sticky=tk.EW, padx=(8, 0), pady=(8, 0))

        wake_debug_var = tk.BooleanVar(value=getattr(self.settings, "wake_debug", False))
        ttk.Checkbutton(frm, text="Enable wake debug logs", variable=wake_debug_var).grid(
            row=voice_row + 3, column=1, sticky=tk.W, pady=(4, 0)
        )

        # Voice lock
        voice_lock_var = tk.BooleanVar(value=getattr(self.settings, "voice_lock_enabled", False))
        ttk.Checkbutton(frm, text="Enable voice lock (respond only to my voice)", variable=voice_lock_var).grid(
            row=voice_row + 4, column=0, columnspan=3, sticky=tk.W, pady=(8, 0)
        )
        ttk.Label(frm, text="Voice lock threshold (0.0-1.0)").grid(row=voice_row + 5, column=0, sticky=tk.W, pady=(4, 0))
        voice_thresh_var = tk.StringVar(value=str(getattr(self.settings, "voice_lock_threshold", 0.75)))
        ttk.Entry(frm, textvariable=voice_thresh_var).grid(row=voice_row + 5, column=1, sticky=tk.EW, padx=(8,0), pady=(4,0))
        ttk.Button(frm, text="Train Wake Voice...", command=self._open_voice_training).grid(row=voice_row + 5, column=2, sticky=tk.E, padx=(8,0))

        # Update save handler to include wake settings
        old_on_save = _on_save
        def _on_save():
            # Call previous save to handle basic fields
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
            # Wake settings
            self.settings.wake_mode = (wake_mode_var.get().strip().lower() or "off")
            self.settings.wake_phrase = (wake_phrase_var.get().strip() or "hey sam")
            self.settings.wake_debug = bool(wake_debug_var.get())
            # Voice lock settings
            self.settings.voice_lock_enabled = bool(voice_lock_var.get())
            try:
                self.settings.voice_lock_threshold = float(voice_thresh_var.get().strip())
            except ValueError:
                messagebox.showerror("Invalid Input", "Voice lock threshold must be a number between 0.0 and 1.0")
                return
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
            # Restart wake listener if configuration changed
            self._init_wake_listener()

        # Replace the button command with new _on_save
        for child in btns.winfo_children():
            if isinstance(child, ttk.Button) and child.cget("text") == "Save":
                child.configure(command=_on_save)

        # Grid weights
        frm.columnconfigure(1, weight=1)
        frm.rowconfigure(4, weight=1)


def main() -> None:
    app = ChatApp()
    app.mainloop()


if __name__ == "__main__":
    main()
