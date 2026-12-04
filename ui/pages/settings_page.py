from PySide6.QtWidgets import (QWidget, QVBoxLayout, QLabel, 
                               QLineEdit, QPushButton, QHBoxLayout, 
                               QSpacerItem, QSizePolicy, QFrame, QFileDialog, QScrollArea)
from PySide6.QtCore import Qt, QTimer, Signal, QObject, QRunnable, QThreadPool, QUrl
from PySide6.QtGui import QDesktopServices
import shiboken6
import tmdb_api
from ui.theme_manager import ThemeManager
from download_manager import DownloadManager
import os


class _AuthSignals(QObject):
    token_ready = Signal(str, str, str)   # request_token, auth_url, error_msg
    auth_checked = Signal(object, str)    # account_dict_or_None, error_msg


class _AuthTokenWorker(QRunnable):
    def __init__(self):
        super().__init__()
        self.signals = _AuthSignals()

    def run(self):
        try:
            token, url = tmdb_api.start_auth_flow()
            self.signals.token_ready.emit(token, url, "")
        except Exception as exc:
            self.signals.token_ready.emit("", "", str(exc))


class _AuthCompleteWorker(QRunnable):
    def __init__(self, request_token: str):
        super().__init__()
        self.request_token = request_token
        self.signals = _AuthSignals()

    def run(self):
        try:
            acct = tmdb_api.complete_auth_flow(self.request_token)
            self.signals.auth_checked.emit(acct, "")
        except Exception as exc:
            self.signals.auth_checked.emit(None, str(exc))


class SettingsPage(QWidget):
    api_key_changed = Signal()
    account_changed = Signal()
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("settingsPage")
        primary = ThemeManager.get_color("primary")
        primary_hover = ThemeManager.lighten_hex(primary, 0.2)

        self.setStyleSheet(f"""
            QWidget#settingsPage {{
                background-color: #0B0D14;
            }}
            QLabel {{
                color: #FFFFFF;
                font-family: 'Segoe UI', Arial, sans-serif;
            }}
            QLineEdit {{
                background-color: #1A1C23;
                border: 1px solid #2D3243;
                border-radius: 8px;
                padding: 12px;
                color: #FFFFFF;
                font-size: 14px;
            }}
            QLineEdit:focus {{
                border: 1px solid {primary};
            }}
            QLineEdit[readOnly="true"] {{
                background-color: transparent;
                border: 1px solid transparent;
                color: #A0AEC0;
            }}
            QPushButton {{
                font-weight: bold;
                font-size: 14px;
                border-radius: 8px;
                padding: 10px 20px;
                border: none;
            }}
            QPushButton#saveBtn {{
                background-color: rgba(255, 255, 255, 0.05);
                color: #FFFFFF;
                border: 1px solid #2D3243;
            }}
            QPushButton#saveBtn:hover {{
                background-color: rgba(255, 255, 255, 0.1);
            }}
            QPushButton#saveBtn:disabled {{
                background-color: rgba(255, 255, 255, 0.02);
                color: #718096;
                border: 1px solid #1E2230;
            }}
            QPushButton#editBtn {{
                background-color: rgba(255, 255, 255, 0.05);
                color: #FFFFFF;
                border: 1px solid #2D3243;
            }}
            QPushButton#editBtn:hover {{
                background-color: rgba(255, 255, 255, 0.1);
            }}
            QPushButton#cancelBtn {{
                background-color: transparent;
                color: #A0AEC0;
            }}
            QPushButton#cancelBtn:hover {{
                color: #FFFFFF;
                background-color: rgba(255, 255, 255, 0.05);
            }}
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")

        container = QWidget()
        container.setObjectName("settingsContainer")
        container.setStyleSheet("QWidget#settingsContainer { background: transparent; }")
        inner_layout = QVBoxLayout(container)
        inner_layout.setContentsMargins(40, 40, 40, 40)
        inner_layout.setSpacing(20)

        # Title
        title_label = QLabel("Settings")
        title_label.setStyleSheet("font-size: 28px; font-weight: bold; margin-bottom: 20px;")
        inner_layout.addWidget(title_label)

        # Card container for API Key
        card = QFrame()
        card.setStyleSheet("""
            QFrame {
                background-color: transparent;
                border: none;
            }
        """)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(24, 24, 24, 24)
        card_layout.setSpacing(16)

        section_title = QLabel("1. Get Movies & Details (TMDB API Key)")
        section_title.setStyleSheet(f"font-size: 18px; font-weight: 600; color: {primary};")
        card_layout.addWidget(section_title)

        desc = QLabel("Enter your TMDB API Key below to fetch movies, TV series, posters, and search results.")
        desc.setStyleSheet("color: #A0AEC0; font-size: 13px;")
        desc.setWordWrap(True)
        card_layout.addWidget(desc)

        self.api_input = QLineEdit()
        self.api_input.setPlaceholderText("Enter TMDB API Key...")
        
        # Initial State: Read-only and masked
        self.api_input.setReadOnly(True)
        self.api_input.setFocusPolicy(Qt.ClickFocus)
        self.api_input.setEchoMode(QLineEdit.Password)
        
        # Pre-fill with current key
        self.current_key = tmdb_api.get_api_key() or ""
        self.api_input.setText(self.current_key)
            
        card_layout.addWidget(self.api_input)

        # Buttons
        btn_layout = QHBoxLayout()
        
        self.edit_btn = QPushButton("Edit")
        self.edit_btn.setObjectName("editBtn")
        self.edit_btn.setCursor(Qt.PointingHandCursor)
        self.edit_btn.clicked.connect(self._on_edit_clicked)
        
        self.save_btn = QPushButton("Save")
        self.save_btn.setObjectName("saveBtn")
        self.save_btn.setCursor(Qt.PointingHandCursor)
        self.save_btn.clicked.connect(self._on_save_clicked)
        self.save_btn.hide()
        
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setObjectName("cancelBtn")
        self.cancel_btn.setCursor(Qt.PointingHandCursor)
        self.cancel_btn.clicked.connect(self._on_cancel_clicked)
        self.cancel_btn.hide()
        
        self.status_msg = QLabel("")
        self.status_msg.setStyleSheet(f"color: {primary}; font-weight: 500;")
        self.status_msg.hide()

        btn_layout.addWidget(self.edit_btn)
        btn_layout.addWidget(self.cancel_btn)
        btn_layout.addWidget(self.save_btn)
        btn_layout.addWidget(self.status_msg)
        btn_layout.addStretch()

        card_layout.addLayout(btn_layout)
        inner_layout.addWidget(card)

        # TMDB Account Sync Card
        acct_card = QFrame()
        acct_card.setStyleSheet("QFrame { background-color: transparent; border: none; }")
        acct_layout = QVBoxLayout(acct_card)
        acct_layout.setContentsMargins(24, 24, 24, 24)
        acct_layout.setSpacing(14)

        acct_title = QLabel("2. Save Movies & Sync Lists (Connect TMDB / Google Account)")
        acct_title.setStyleSheet(f"font-size: 18px; font-weight: 600; color: {primary};")
        acct_layout.addWidget(acct_title)

        acct_desc = QLabel(
            "Sign in via your browser (using your TMDB or Google-linked TMDB account) to save your Collection, Wishlist, and Analytics online—no local database required."
        )
        acct_desc.setStyleSheet("color: #A0AEC0; font-size: 13px;")
        acct_desc.setWordWrap(True)
        acct_layout.addWidget(acct_desc)

        self.acct_status_lbl = QLabel("")
        self.acct_status_lbl.setWordWrap(True)
        acct_layout.addWidget(self.acct_status_lbl)

        acct_btn_row = QHBoxLayout()
        self.connect_acct_btn = QPushButton("Connect TMDB / Google Account")
        self.connect_acct_btn.setObjectName("saveBtn")
        self.connect_acct_btn.setCursor(Qt.PointingHandCursor)
        self.connect_acct_btn.clicked.connect(self._on_connect_clicked)

        self.cancel_auth_btn = QPushButton("Cancel")
        self.cancel_auth_btn.setObjectName("cancelBtn")
        self.cancel_auth_btn.setCursor(Qt.PointingHandCursor)
        self.cancel_auth_btn.clicked.connect(self._cancel_auth_poll)
        self.cancel_auth_btn.hide()

        self.disconnect_acct_btn = QPushButton("Disconnect")
        self.disconnect_acct_btn.setObjectName("editBtn")
        self.disconnect_acct_btn.setCursor(Qt.PointingHandCursor)
        self.disconnect_acct_btn.clicked.connect(self._on_disconnect_clicked)

        acct_btn_row.addWidget(self.connect_acct_btn)
        acct_btn_row.addWidget(self.cancel_auth_btn)
        acct_btn_row.addWidget(self.disconnect_acct_btn)
        acct_btn_row.addStretch()
        acct_layout.addLayout(acct_btn_row)
        inner_layout.addWidget(acct_card)

        self._pending_request_token = None
        self._auth_poll_attempts = 0
        self._auth_poll_in_flight = False
        self._auth_workers: set = set()
        self._auth_timer = QTimer(self)
        self._auth_timer.setInterval(2000)
        self._auth_timer.timeout.connect(self._poll_auth_status)
        self._refresh_account_ui()
        
        # Download Directory Card
        dl_card = QFrame()
        dl_card.setStyleSheet("QFrame { background-color: transparent; border: none; }")
        dl_card_layout = QVBoxLayout(dl_card)
        dl_card_layout.setContentsMargins(24, 24, 24, 24)
        dl_card_layout.setSpacing(16)
        
        dl_title = QLabel("Download Directory")
        dl_title.setStyleSheet(f"font-size: 18px; font-weight: 600; color: {primary};")
        dl_card_layout.addWidget(dl_title)
        
        dl_desc = QLabel("Select the target folder where your movies and TV series downloads should be saved.")
        dl_desc.setStyleSheet("color: #A0AEC0; font-size: 13px;")
        dl_desc.setWordWrap(True)
        dl_card_layout.addWidget(dl_desc)
        
        dl_input_layout = QHBoxLayout()
        self.dl_input = QLineEdit()
        self.dl_input.setReadOnly(True)
        self.dl_input.setFocusPolicy(Qt.ClickFocus)
        self.dl_input.setText(DownloadManager().download_path)
        
        self.dl_browse_btn = QPushButton("Browse")
        self.dl_browse_btn.setObjectName("editBtn")
        self.dl_browse_btn.setCursor(Qt.PointingHandCursor)
        self.dl_browse_btn.clicked.connect(self._on_browse_clicked)
        
        dl_input_layout.addWidget(self.dl_input)
        dl_input_layout.addWidget(self.dl_browse_btn)
        
        dl_card_layout.addLayout(dl_input_layout)
        inner_layout.addWidget(dl_card)
        
        # Appearance Card
        appearance_card = QFrame()
        appearance_card.setStyleSheet("QFrame { background-color: transparent; border: none; }")
        app_card_layout = QVBoxLayout(appearance_card)
        app_card_layout.setContentsMargins(24, 24, 24, 24)
        app_card_layout.setSpacing(16)
        
        app_title = QLabel("Appearance")
        app_title.setStyleSheet(f"font-size: 18px; font-weight: 600; color: {primary};")
        app_card_layout.addWidget(app_title)
        
        app_desc = QLabel("Select your preferred accent color theme. Changes are applied instantly across the entire application.")
        app_desc.setStyleSheet("color: #A0AEC0; font-size: 13px;")
        app_desc.setWordWrap(True)
        app_card_layout.addWidget(app_desc)
        
        themes_layout = QHBoxLayout()
        themes_layout.setSpacing(15)
        
        self.theme_btns = {}
        for theme_name, colors in ThemeManager.THEMES.items():
            btn = QPushButton()
            btn.setFixedSize(40, 40)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(theme_name)
            self.theme_btns[theme_name] = btn
            btn.clicked.connect(lambda checked=False, t=theme_name: self._change_theme(t))
            themes_layout.addWidget(btn)
            
        themes_layout.addStretch()
        app_card_layout.addLayout(themes_layout)
        inner_layout.addWidget(appearance_card)

        inner_layout.addStretch()
        scroll.setWidget(container)
        layout.addWidget(scroll)
        
        self._update_theme_buttons()
        ThemeManager.apply_theme_to_widget(self)

    def _update_theme_buttons(self):
        current = ThemeManager.get_current_theme_name()
        for theme_name, btn in self.theme_btns.items():
            primary = ThemeManager.THEMES[theme_name]["primary"]
            
            if theme_name == current:
                btn.setText("✓")
                btn.setStyleSheet(f"""
                    /* NOTHEME */
                    QPushButton {{
                        background-color: {primary};
                        border-radius: 20px;
                        color: #0B0D14; /* Dark contrast for the checkmark */
                        font-weight: bold;
                        font-size: 20px;
                        border: none;
                        padding: 0px;
                    }}
                """)
            else:
                btn.setText("")
                btn.setStyleSheet(f"""
                    /* NOTHEME */
                    QPushButton {{
                        background-color: {primary};
                        border-radius: 20px;
                        border: none;
                        padding: 0px;
                    }}
                """)

    def _change_theme(self, theme_name):
        ThemeManager.set_theme(theme_name)
        self._update_theme_buttons()

    def _set_edit_mode(self, editing):
        self.api_input.setReadOnly(not editing)
        self.api_input.setFocusPolicy(Qt.StrongFocus if editing else Qt.ClickFocus)
        self.api_input.setEchoMode(QLineEdit.Normal if editing else QLineEdit.Password)
        
        self.edit_btn.setVisible(not editing)
        self.save_btn.setVisible(editing)
        self.cancel_btn.setVisible(editing)
        
        if editing:
            self.api_input.setFocus()
            self.status_msg.hide()
            # Force style re-evaluation for the readOnly state
            self.api_input.style().unpolish(self.api_input)
            self.api_input.style().polish(self.api_input)
        else:
            self.api_input.deselect()
            self.edit_btn.setFocus()
            self.api_input.style().unpolish(self.api_input)
            self.api_input.style().polish(self.api_input)

    def _on_edit_clicked(self):
        self._set_edit_mode(True)

    def _on_cancel_clicked(self):
        self.api_input.setText(self.current_key)
        self._set_edit_mode(False)

    def _on_save_clicked(self):
        new_key = self.api_input.text().strip()
        if new_key:
            tmdb_api.set_api_key(new_key)
            self.current_key = new_key
            self._set_edit_mode(False)
            
            self.status_msg.setText("✓ Saved successfully!")
            self.status_msg.setStyleSheet(f"color: {ThemeManager.get_color('primary')}; font-weight: 500;")
            
            # Emit signal to let MainWindow know it needs to refresh the app
            self._refresh_account_ui()
            self.api_key_changed.emit()
        else:
            self.status_msg.setText("Error: API Key cannot be empty.")
            self.status_msg.setStyleSheet("color: #E53E3E; font-weight: 500;")
            
        self.status_msg.show()
        QTimer.singleShot(3000, self.status_msg.hide)

    def showEvent(self, event):
        super().showEvent(event)
        if not self._pending_request_token:
            self._refresh_account_ui()

    def _clear_button_focus(self, *buttons):
        for btn in buttons:
            if btn.hasFocus():
                btn.clearFocus()

    def _refresh_account_ui(self):
        primary = ThemeManager.get_color("primary")
        if tmdb_api.is_account_connected():
            uname = tmdb_api.get_account_username() or "TMDB User"
            self.acct_status_lbl.setText(f"✓ Connected as {uname} — Collection & Wishlist sync enabled")
            self.acct_status_lbl.setStyleSheet(f"color: {primary}; font-size: 14px; font-weight: 600;")
            self._clear_button_focus(self.connect_acct_btn, self.cancel_auth_btn)
            self.connect_acct_btn.hide()
            self.cancel_auth_btn.hide()
            self.disconnect_acct_btn.show()
        elif not tmdb_api.get_api_key():
            self.acct_status_lbl.setText("Save your TMDB API Key in Step 1 first to enable account connection.")
            self.acct_status_lbl.setStyleSheet("color: #A0AEC0; font-size: 14px;")
            self._clear_button_focus(self.connect_acct_btn, self.cancel_auth_btn, self.disconnect_acct_btn)
            self.connect_acct_btn.setText("Connect TMDB / Google Account")
            self.connect_acct_btn.setEnabled(False)
            self.connect_acct_btn.show()
            self.cancel_auth_btn.hide()
            self.disconnect_acct_btn.hide()
        elif tmdb_api.is_session_expired():
            self.acct_status_lbl.setText("TMDB session expired or revoked — click below to reconnect in your browser.")
            self.acct_status_lbl.setStyleSheet("color: #ED8936; font-size: 14px; font-weight: 500;")
            self._clear_button_focus(self.cancel_auth_btn, self.disconnect_acct_btn)
            self.connect_acct_btn.setText("Reconnect TMDB / Google Account")
            self.connect_acct_btn.setEnabled(True)
            self.connect_acct_btn.show()
            self.cancel_auth_btn.hide()
            self.disconnect_acct_btn.hide()
        else:
            self.acct_status_lbl.setText("Not connected — click below to sign in with TMDB / Google in your browser.")
            self.acct_status_lbl.setStyleSheet("color: #A0AEC0; font-size: 14px;")
            self._clear_button_focus(self.cancel_auth_btn, self.disconnect_acct_btn)
            self.connect_acct_btn.setText("Connect TMDB / Google Account")
            self.connect_acct_btn.setEnabled(True)
            self.connect_acct_btn.show()
            self.cancel_auth_btn.hide()
            self.disconnect_acct_btn.hide()

    def _on_connect_clicked(self):
        if not tmdb_api.get_api_key():
            self.acct_status_lbl.setText("Error: Please save a TMDB API Key first.")
            self.acct_status_lbl.setStyleSheet("color: #E53E3E; font-size: 14px; font-weight: 500;")
            return

        # Clear focus before disabling so Qt never transfers Tab focus to read-only QLineEdits
        self.connect_acct_btn.clearFocus()
        self.connect_acct_btn.setEnabled(False)
        self.connect_acct_btn.setText("Opening Browser...")
        self.acct_status_lbl.setText("Requesting TMDB authorization token...")
        self.acct_status_lbl.setStyleSheet("color: #A0AEC0; font-size: 14px;")

        worker = _AuthTokenWorker()
        self._auth_workers.add(worker)
        worker.signals.token_ready.connect(lambda tok, url, err, w=worker: self._on_token_ready(tok, url, err, w))
        QThreadPool.globalInstance().start(worker)

    def _on_token_ready(self, request_token: str, auth_url: str, error_msg: str, worker):
        self._auth_workers.discard(worker)
        if not shiboken6.isValid(self):
            return
        if error_msg or not request_token:
            self.acct_status_lbl.setText(f"Connection error: {error_msg or 'Failed to get token'}")
            self.acct_status_lbl.setStyleSheet("color: #E53E3E; font-size: 14px;")
            self.connect_acct_btn.setText("Connect TMDB / Google Account")
            self.connect_acct_btn.setEnabled(True)
            return

        self._pending_request_token = request_token
        self._auth_poll_attempts = 0
        self._auth_poll_in_flight = False
        QDesktopServices.openUrl(QUrl(auth_url))
        primary = ThemeManager.get_color("primary")
        self.acct_status_lbl.setText("Click 'Approve' in your browser — CinemaPy will finish connecting automatically...")
        self.acct_status_lbl.setStyleSheet(f"color: {primary}; font-size: 14px;")
        self.connect_acct_btn.setText("Waiting for Approval...")
        self.cancel_auth_btn.show()
        self._auth_timer.start()

    def _poll_auth_status(self):
        if not self._pending_request_token or self._auth_poll_in_flight:
            return
        self._auth_poll_attempts += 1
        if self._auth_poll_attempts > 60:
            self._cancel_auth_poll("Timed out waiting for browser approval. Click Connect to try again.")
            return

        self._auth_poll_in_flight = True
        worker = _AuthCompleteWorker(self._pending_request_token)
        self._auth_workers.add(worker)
        worker.signals.auth_checked.connect(lambda acct, err, w=worker: self._on_auth_checked(acct, err, w))
        QThreadPool.globalInstance().start(worker)

    def _on_auth_checked(self, acct, error_msg: str, worker):
        self._auth_workers.discard(worker)
        self._auth_poll_in_flight = False
        if not shiboken6.isValid(self):
            return
        if error_msg:
            self._cancel_auth_poll(f"Connection failed: {error_msg}")
            return
        if acct:
            self._auth_timer.stop()
            self._pending_request_token = None
            self._refresh_account_ui()
            self.account_changed.emit()

    def _cancel_auth_poll(self, msg: str = "Connection canceled."):
        self._auth_timer.stop()
        self._pending_request_token = None
        self._auth_poll_in_flight = False
        self._refresh_account_ui()
        if msg:
            self.acct_status_lbl.setText(msg)
            self.acct_status_lbl.setStyleSheet("color: #A0AEC0; font-size: 14px;")

    def _on_disconnect_clicked(self):
        self._auth_timer.stop()
        tmdb_api.disconnect_account()
        self._refresh_account_ui()
        self.account_changed.emit()

    def _on_browse_clicked(self):
        current_dir = self.dl_input.text()
        if not os.path.exists(current_dir):
            current_dir = os.path.expanduser("~")
            
        dir_path = QFileDialog.getExistingDirectory(self, "Select Download Directory", current_dir)
        if dir_path:
            # Fix path separators to match OS
            dir_path = os.path.normpath(dir_path)
            self.dl_input.setText(dir_path)
            DownloadManager().set_download_path(dir_path)
