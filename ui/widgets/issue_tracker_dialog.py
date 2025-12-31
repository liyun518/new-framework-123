 # -*- coding: utf-8 -*-

import os
import threading

from PyQt5.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QTextEdit,
    QLabel,
    QComboBox,
    QCheckBox,
    QFileDialog,
    QMessageBox,
    QInputDialog,
    QApplication,
)
from PyQt5.QtCore import Qt, QEvent


class _RunOnUiEvent(QEvent):
    _TYPE = None

    def __init__(self, fn):
        if _RunOnUiEvent._TYPE is None:
            try:
                _RunOnUiEvent._TYPE = QEvent.Type(QEvent.registerEventType())
            except Exception:
                _RunOnUiEvent._TYPE = QEvent.Type(QEvent.User)
        super().__init__(_RunOnUiEvent._TYPE)
        self.fn = fn


class IssueTrackerDialog(QDialog):
    def __init__(self, parent=None, *, issue_store=None, project_root: str = '', config_manager=None):
        super().__init__(parent)
        self.issue_store = issue_store
        self.project_root = str(project_root or '')
        self.config_manager = config_manager

        self._current_thread_id = ''
        self._session_add_count = 0

        try:
            self.setWindowTitle('问题库')
        except Exception:
            pass
        try:
            self.resize(1100, 680)
        except Exception:
            pass

        root = QVBoxLayout(self)

        try:
            self._apply_accessibility_defaults()
        except Exception:
            pass

        top = QHBoxLayout()
        self.edit_search = QLineEdit()
        self.edit_search.setPlaceholderText('搜索（标题/描述/标签/ID）')
        btn_refresh = QPushButton('刷新')
        btn_new = QPushButton('新增问题')
        btn_settings = QPushButton('设置')
        top.addWidget(QLabel('搜索:'))
        top.addWidget(self.edit_search, 1)
        top.addWidget(btn_refresh)
        top.addWidget(btn_new)
        top.addWidget(btn_settings)
        root.addLayout(top)

        pref = QHBoxLayout()
        self.cmb_font = QComboBox()
        self.cmb_font.addItems(['14', '16', '18', '20', '22', '24'])
        self.cmb_model = QComboBox()
        self.cmb_model.addItems(['Cascade', 'GPT-4', 'Claude', 'DeepSeek', '自定义'])
        self.cmb_rate = QComboBox()
        self.cmb_rate.addItems(['180', '200', '220', '240', '260'])
        self.chk_tts = QCheckBox('语音播报')
        self.chk_stt = QCheckBox('语音听写')
        self.chk_auto_voice = QCheckBox('自动播报')
        btn_speak = QPushButton('播报提示')
        btn_listen = QPushButton('开始听写')
        pref.addWidget(QLabel('字体:'))
        pref.addWidget(self.cmb_font)
        pref.addSpacing(10)
        pref.addWidget(QLabel('模型:'))
        pref.addWidget(self.cmb_model)
        pref.addSpacing(10)
        pref.addWidget(QLabel('语速:'))
        pref.addWidget(self.cmb_rate)
        pref.addSpacing(10)
        pref.addWidget(self.chk_tts)
        pref.addWidget(self.chk_stt)
        pref.addWidget(self.chk_auto_voice)
        pref.addWidget(btn_speak)
        pref.addWidget(btn_listen)
        pref.addStretch(1)
        root.addLayout(pref)

        mid = QHBoxLayout()

        self.tbl = QTableWidget()
        self.tbl.setColumnCount(5)
        self.tbl.setHorizontalHeaderLabels(['ID', '标题', '状态', '标签', '更新时间'])
        try:
            self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        except Exception:
            pass
        try:
            self.tbl.setSelectionBehavior(self.tbl.SelectRows)
            self.tbl.setEditTriggers(self.tbl.NoEditTriggers)
        except Exception:
            pass
        mid.addWidget(self.tbl, 2)

        right = QVBoxLayout()
        self.lbl_cur = QLabel('未选择')
        right.addWidget(self.lbl_cur)

        self.txt_detail = QTextEdit()
        self.txt_detail.setReadOnly(True)
        right.addWidget(self.txt_detail, 2)

        self.txt_entries = QTextEdit()
        self.txt_entries.setReadOnly(True)
        right.addWidget(self.txt_entries, 2)

        add_row = QHBoxLayout()
        self.cmb_type = QComboBox()
        self.cmb_type.addItems(['progress', 'note', 'decision', 'error', 'done'])
        self.edit_add = QLineEdit()
        self.edit_add.setPlaceholderText('追加进展/备注（回车也可提交）')
        btn_add = QPushButton('追加')
        add_row.addWidget(self.cmb_type)
        add_row.addWidget(self.edit_add, 1)
        add_row.addWidget(btn_add)
        right.addLayout(add_row)

        link_row = QHBoxLayout()
        self.edit_file = QLineEdit()
        self.edit_file.setPlaceholderText('关联文件路径（可选）')
        self.edit_line = QLineEdit()
        self.edit_line.setPlaceholderText('行号范围，如 100-120（可选）')
        btn_link = QPushButton('关联')
        link_row.addWidget(self.edit_file, 1)
        link_row.addWidget(self.edit_line)
        link_row.addWidget(btn_link)
        right.addLayout(link_row)

        btns = QHBoxLayout()
        btn_open_folder = QPushButton('打开备份目录')
        btn_export = QPushButton('导出Zip')
        btn_prompt = QPushButton('续聊提示词')
        btn_snapshot = QPushButton('保存版本点')
        btn_restore = QPushButton('还原版本点')
        btn_solved = QPushButton('标记已解决')
        self.chk_source = QCheckBox('导出包含源码快照')
        btns.addWidget(btn_open_folder)
        btns.addWidget(btn_export)
        btns.addWidget(btn_prompt)
        btns.addWidget(btn_snapshot)
        btns.addWidget(btn_restore)
        btns.addWidget(self.chk_source)
        btns.addStretch(1)
        btns.addWidget(btn_solved)
        right.addLayout(btns)

        mid.addLayout(right, 3)
        root.addLayout(mid, 1)

        btn_refresh.clicked.connect(self.refresh)
        btn_new.clicked.connect(self._new_thread)
        btn_settings.clicked.connect(self._open_settings)
        btn_add.clicked.connect(self._add_entry)
        btn_link.clicked.connect(self._add_link)
        btn_export.clicked.connect(self._export_zip)
        btn_prompt.clicked.connect(self._copy_continue_prompt)
        btn_snapshot.clicked.connect(self._create_snapshot)
        btn_restore.clicked.connect(self._restore_snapshot)
        btn_open_folder.clicked.connect(self._open_folder)
        btn_solved.clicked.connect(self._mark_solved)
        btn_speak.clicked.connect(self._speak_continue_prompt)
        btn_listen.clicked.connect(self._start_listen)

        self.cmb_font.currentTextChanged.connect(self._on_font_changed)
        self.cmb_model.currentTextChanged.connect(self._on_model_changed)
        self.cmb_rate.currentTextChanged.connect(self._on_voice_rate_changed)
        self.chk_tts.stateChanged.connect(self._on_tts_changed)
        self.chk_stt.stateChanged.connect(self._on_stt_changed)
        self.chk_auto_voice.stateChanged.connect(self._on_voice_auto_changed)
        self.edit_search.returnPressed.connect(self.refresh)
        self.edit_add.returnPressed.connect(self._add_entry)
        self.tbl.itemSelectionChanged.connect(self._on_select)

        self.refresh()

        try:
            self._load_prefs_from_config()
        except Exception:
            pass

    def event(self, e):
        try:
            if isinstance(e, _RunOnUiEvent):
                try:
                    if callable(getattr(e, 'fn', None)):
                        e.fn()
                except Exception:
                    pass
                return True
        except Exception:
            pass
        return super().event(e)

    def _run_on_ui(self, fn):
        try:
            QApplication.instance().postEvent(self, _RunOnUiEvent(fn))
        except Exception:
            try:
                fn()
            except Exception:
                pass

    def _apply_accessibility_defaults(self):
        try:
            self.setMinimumSize(1100, 680)
        except Exception:
            pass

        high_contrast = True
        try:
            cfg = self.config_manager
            if cfg is not None:
                high_contrast = bool(cfg.get_bool('ISSUE_TRACKER', 'HIGH_CONTRAST', True))
        except Exception:
            high_contrast = True

        if high_contrast:
            try:
                self.setStyleSheet(
                    "QDialog{background:#111;color:#fff;} QLabel{color:#fff;font-size:16pt;} "
                    "QLineEdit,QTextEdit,QTableWidget,QComboBox{background:#000;color:#fff;font-size:16pt;} "
                    "QPushButton{font-size:16pt;padding:10px 14px;} QCheckBox{font-size:16pt;}"
                )
            except Exception:
                pass

    def _save_pref(self, key: str, val: str):
        cfg = self.config_manager
        if cfg is None:
            return
        try:
            cfg.set('ISSUE_TRACKER', str(key), str(val))
            cfg.save()
        except Exception:
            pass

    def _load_prefs_from_config(self):
        cfg = self.config_manager
        if cfg is None:
            return

        try:
            fs = str(cfg.get('ISSUE_TRACKER', 'FONT_SIZE_PT', '16') or '16').strip()
        except Exception:
            fs = '16'
        if fs not in [self.cmb_font.itemText(i) for i in range(self.cmb_font.count())]:
            try:
                self.cmb_font.addItem(fs)
            except Exception:
                pass
        try:
            self.cmb_font.setCurrentText(fs)
        except Exception:
            pass
        try:
            self._set_global_font_size(int(float(fs)))
        except Exception:
            pass

        try:
            mn = str(cfg.get('ISSUE_TRACKER', 'MODEL_NAME', 'Cascade') or 'Cascade').strip()
        except Exception:
            mn = 'Cascade'
        if mn not in [self.cmb_model.itemText(i) for i in range(self.cmb_model.count())]:
            try:
                self.cmb_model.addItem(mn)
            except Exception:
                pass
        try:
            self.cmb_model.setCurrentText(mn)
        except Exception:
            pass

        try:
            rate = str(cfg.get('ISSUE_TRACKER', 'VOICE_RATE', '220') or '220').strip()
        except Exception:
            rate = '220'
        if rate not in [self.cmb_rate.itemText(i) for i in range(self.cmb_rate.count())]:
            try:
                self.cmb_rate.addItem(rate)
            except Exception:
                pass
        try:
            self.cmb_rate.setCurrentText(rate)
        except Exception:
            pass

        try:
            self.chk_tts.setChecked(bool(cfg.get_bool('ISSUE_TRACKER', 'VOICE_TTS', False)))
        except Exception:
            pass
        try:
            self.chk_stt.setChecked(bool(cfg.get_bool('ISSUE_TRACKER', 'VOICE_STT', False)))
        except Exception:
            pass
        try:
            self.chk_auto_voice.setChecked(bool(cfg.get_bool('ISSUE_TRACKER', 'VOICE_AUTO', False)))
        except Exception:
            pass

    def _set_global_font_size(self, pt: int):
        try:
            f = self.font()
            f.setPointSize(int(pt))
            self.setFont(f)
        except Exception:
            pass

    def _on_font_changed(self, v: str):
        try:
            pt = int(float(v))
        except Exception:
            pt = 16
        self._set_global_font_size(pt)
        self._save_pref('FONT_SIZE_PT', str(pt))

    def _on_model_changed(self, v: str):
        self._save_pref('MODEL_NAME', str(v))

    def _on_voice_rate_changed(self, v: str):
        try:
            rv = str(int(float(v)))
        except Exception:
            rv = '220'
        self._save_pref('VOICE_RATE', rv)

    def _on_tts_changed(self, _state: int):
        try:
            on = '1' if bool(self.chk_tts.isChecked()) else '0'
        except Exception:
            on = '0'
        self._save_pref('VOICE_TTS', on)

    def _on_stt_changed(self, _state: int):
        try:
            on = '1' if bool(self.chk_stt.isChecked()) else '0'
        except Exception:
            on = '0'
        self._save_pref('VOICE_STT', on)

    def _on_voice_auto_changed(self, _state: int):
        try:
            on = '1' if bool(self.chk_auto_voice.isChecked()) else '0'
        except Exception:
            on = '0'
        self._save_pref('VOICE_AUTO', on)

    def _open_settings(self):
        try:
            QMessageBox.information(
                self,
                '设置说明',
                '你可以在这里调大字体、选择模型偏好、设置语速、开启语音播报/听写。\n'
                '备份目录位置由 config.ini 的 [ISSUE_TRACKER] BACKUP_ROOT 控制。'
            )
        except Exception:
            pass

    def _short_voice_text(self, txt: str) -> str:
        s = str(txt or '').strip()
        if not s:
            return ''
        if len(s) > 60:
            s = s[:60] + '。'
        return s

    def _speak_text(self, txt: str):
        try:
            if not bool(self.chk_tts.isChecked()):
                return
        except Exception:
            return

        s = self._short_voice_text(txt)
        if not s:
            return

        try:
            import pyttsx3
        except Exception:
            try:
                QMessageBox.information(self, '提示', '语音播报需要安装 pyttsx3（已写入 requirements.txt）。')
            except Exception:
                pass
            return

        def _worker():
            try:
                engine = pyttsx3.init()
                try:
                    r0 = int(float(self.cmb_rate.currentText() or 220))
                except Exception:
                    r0 = 220
                try:
                    engine.setProperty('rate', int(r0))
                except Exception:
                    pass

                # 尽量选择中文/普通话语音（取决于系统已安装的 voice）
                try:
                    voices = engine.getProperty('voices') or []
                except Exception:
                    voices = []
                pick = None
                for v in voices:
                    try:
                        name = str(getattr(v, 'name', '') or '').lower()
                        vid = str(getattr(v, 'id', '') or '').lower()
                    except Exception:
                        name, vid = '', ''
                    if any(k in name for k in ('chinese', 'zh', 'mandarin', 'putonghua', '普通话', '中文')) or any(
                        k in vid for k in ('zh', 'chinese')
                    ):
                        pick = getattr(v, 'id', None)
                        break
                if pick:
                    try:
                        engine.setProperty('voice', pick)
                    except Exception:
                        pass

                engine.say(s)
                engine.runAndWait()
            except Exception:
                return

        try:
            threading.Thread(target=_worker, daemon=True).start()
        except Exception:
            try:
                _worker()
            except Exception:
                pass

    def _auto_speak(self, txt: str):
        try:
            if bool(self.chk_auto_voice.isChecked()):
                self._speak_text(txt)
        except Exception:
            pass

    def _on_tts_changed(self, _state: int):
        try:
            on = '1' if bool(self.chk_tts.isChecked()) else '0'
        except Exception:
            on = '0'
        self._save_pref('VOICE_TTS', on)

    def _on_stt_changed(self, _state: int):
        try:
            on = '1' if bool(self.chk_stt.isChecked()) else '0'
        except Exception:
            on = '0'
        self._save_pref('VOICE_STT', on)

    def _on_voice_auto_changed(self, _state: int):
        try:
            on = '1' if bool(self.chk_auto_voice.isChecked()) else '0'
        except Exception:
            on = '0'
        self._save_pref('VOICE_AUTO', on)

    def _on_voice_rate_changed(self, v: str):
        try:
            rv = str(int(float(v)))
        except Exception:
            rv = '220'
        self._save_pref('VOICE_RATE', rv)

    def _open_settings(self):
        try:
            QMessageBox.information(
                self,
                '设置说明',
                '你可以在这里调大字体、选择模型偏好、设置语速、开启语音播报/听写。\n'
                '备份目录位置由 config.ini 的 [ISSUE_TRACKER] BACKUP_ROOT 控制。'
            )
        except Exception:
            pass

    def _short_voice_text(self, txt: str) -> str:
        s = str(txt or '').strip()
        if not s:
            return ''
        # 老年友好：只播报短句，避免长文逐字慢读
        if len(s) > 60:
            s = s[:60] + '。'
        return s

    def _speak_text(self, txt: str):
        try:
            if not bool(self.chk_tts.isChecked()):
                return
        except Exception:
            return

        s = self._short_voice_text(txt)
        if not s:
            return

        try:
            import pyttsx3
        except Exception:
            try:
                QMessageBox.information(self, '提示', '语音播报需要安装 pyttsx3。')
            except Exception:
                pass
            return

        def _worker():
            try:
                engine = pyttsx3.init()

                try:
                    r0 = int(float(self.cmb_rate.currentText() or 220))
                except Exception:
                    r0 = 220
                try:
                    engine.setProperty('rate', int(r0))
                except Exception:
                    pass

                # 尽量选择中文/普通话语音（取决于系统已安装的 voice）
                try:
                    voices = engine.getProperty('voices') or []
                except Exception:
                    voices = []
                pick = None
                for v in voices:
                    try:
                        name = str(getattr(v, 'name', '') or '').lower()
                        vid = str(getattr(v, 'id', '') or '').lower()
                    except Exception:
                        name, vid = '', ''
                    if any(k in name for k in ('chinese', 'zh', 'mandarin', 'putonghua', '普通话', '中文')) or any(
                        k in vid for k in ('zh', 'chinese')
                    ):
                        pick = getattr(v, 'id', None)
                        break
                if pick:
                    try:
                        engine.setProperty('voice', pick)
                    except Exception:
                        pass

                engine.say(s)
                engine.runAndWait()
            except Exception:
                return

        try:
            threading.Thread(target=_worker, daemon=True).start()
        except Exception:
            try:
                _worker()
            except Exception:
                pass

    def _auto_speak(self, txt: str):
        try:
            if bool(self.chk_auto_voice.isChecked()):
                self._speak_text(txt)
        except Exception:
            pass

    def _speak_continue_prompt(self):
        # 不朗读长文，只做短句提示
        tid = str(self._current_thread_id or '').strip()
        if tid:
            self._speak_text('提示已准备好。你可以点击续聊提示词按钮复制。')
        else:
            self._speak_text('请先选择一个问题。')

    def _start_listen(self):
        try:
            if not bool(self.chk_stt.isChecked()):
                self._speak_text('请先勾选语音听写。')
                return
        except Exception:
            return

        try:
            self._auto_speak('开始听写，请说话。')
        except Exception:
            pass

        def _worker():
            try:
                import speech_recognition as sr
            except Exception:
                try:
                    QMessageBox.information(self, '提示', '语音听写需要安装 SpeechRecognition 和 PyAudio。')
                except Exception:
                    pass
                return

            r = sr.Recognizer()
            try:
                with sr.Microphone() as source:
                    try:
                        r.adjust_for_ambient_noise(source, duration=0.6)
                    except Exception:
                        pass
                    try:
                        audio = r.listen(source, timeout=5, phrase_time_limit=8)
                    except Exception:
                        return
            except Exception:
                return

            lang = 'zh-CN'
            try:
                cfg = self.config_manager
                if cfg is not None:
                    lang = str(cfg.get('ISSUE_TRACKER', 'VOICE_LANG', 'zh-CN') or 'zh-CN').strip()
            except Exception:
                lang = 'zh-CN'

            text = ''
            try:
                text = r.recognize_google(audio, language=lang)
            except Exception:
                text = ''

            if not text:
                return

            def _apply():
                try:
                    cur = str(self.edit_add.text() or '').strip()
                except Exception:
                    cur = ''
                try:
                    self.edit_add.setText((cur + ' ' + str(text)).strip())
                except Exception:
                    pass
                self._auto_speak('已识别语音输入。')

            try:
                QApplication.instance().postEvent(self, _RunOnUiEvent(_apply))
            except Exception:
                try:
                    _apply()
                except Exception:
                    pass

        try:
            threading.Thread(target=_worker, daemon=True).start()
        except Exception:
            try:
                _worker()
            except Exception:
                pass

    def refresh(self):
        q = str(self.edit_search.text() or '').strip()
        rows = []
        try:
            if self.issue_store is not None:
                rows = self.issue_store.list_threads(query=q, limit=800) or []
        except Exception:
            rows = []
        self.tbl.setRowCount(len(rows))
        for i, r in enumerate(rows):
            tid = str(r.get('thread_id') or '')
            self.tbl.setItem(i, 0, QTableWidgetItem(tid))
            self.tbl.setItem(i, 1, QTableWidgetItem(str(r.get('title') or '')))
            self.tbl.setItem(i, 2, QTableWidgetItem(str(r.get('status') or '')))
            self.tbl.setItem(i, 3, QTableWidgetItem(str(r.get('tags') or '')))
            self.tbl.setItem(i, 4, QTableWidgetItem(str(r.get('updated_at') or '')))

    def _on_select(self):
        items = self.tbl.selectedItems() or []
        if not items:
            self._current_thread_id = ''
            self.lbl_cur.setText('未选择')
            self.txt_detail.setPlainText('')
            self.txt_entries.setPlainText('')
            return
        tid = items[0].text().strip()
        self._load_thread(tid)

    def _load_thread(self, tid: str):
        self._current_thread_id = tid
        try:
            th = self.issue_store.get_thread(tid) if self.issue_store is not None else None
        except Exception:
            th = None
        if not th:
            self.lbl_cur.setText('未选择')
            self.txt_detail.setPlainText('')
            self.txt_entries.setPlainText('')
            return

        self.lbl_cur.setText(f"当前: {th.get('title')}  ({tid})")
        detail = []
        detail.append(f"ID: {tid}")
        detail.append(f"状态: {th.get('status')}")
        detail.append(f"标签: {th.get('tags')}")
        detail.append(f"创建: {th.get('created_at')}")
        detail.append(f"更新: {th.get('updated_at')}")
        detail.append('')
        detail.append(str(th.get('description') or ''))

        links_txt = []
        try:
            links = self.issue_store.list_links(tid) if self.issue_store is not None else []
        except Exception:
            links = []
        if links:
            links_txt.append('')
            links_txt.append('---')
            links_txt.append('关联:')
            for lk in links:
                fp = lk.get('file_path') or ''
                ls = lk.get('line_start') or 0
                le = lk.get('line_end') or 0
                note = lk.get('note') or ''
                s = f"{fp}:{ls}-{le} {note}".strip()
                links_txt.append(s)

        self.txt_detail.setPlainText('\n'.join(detail + links_txt))

        try:
            ents = self.issue_store.list_entries(tid) if self.issue_store is not None else []
        except Exception:
            ents = []
        lines = []
        for e in ents:
            lines.append(f"[{e.get('created_at')}] ({e.get('type')}) {e.get('content')}")
        self.txt_entries.setPlainText('\n'.join(lines))

    def _new_thread(self):
        title, ok = QInputDialog.getText(self, '新增问题', '标题（必填）:')
        if not ok:
            return
        title = str(title or '').strip()
        if not title:
            return

        desc, ok2 = QInputDialog.getMultiLineText(self, '新增问题', '你原话/现象描述（可粘贴）:', '')
        if not ok2:
            return

        tags, _ = QInputDialog.getText(self, '新增问题', '标签（可选，逗号分隔）:')

        tid = ''
        try:
            if self.issue_store is not None:
                tid = self.issue_store.create_thread(title=title, description=str(desc or ''), status='open', tags=str(tags or ''))
                self.issue_store.add_entry(thread_id=tid, content=f"session_id={getattr(self.issue_store, 'session_id', '')}", entry_type='session')
        except Exception as e:
            QMessageBox.warning(self, '失败', f'创建失败: {e}')
            return

        self.refresh()
        if tid:
            self._load_thread(tid)

    def _add_entry(self):
        tid = str(self._current_thread_id or '').strip()
        if not tid:
            return
        content = str(self.edit_add.text() or '').strip()
        if not content:
            return
        tp = str(self.cmb_type.currentText() or 'progress')
        ok = False
        try:
            if self.issue_store is not None:
                ok = bool(self.issue_store.add_entry(thread_id=tid, content=content, entry_type=tp))
        except Exception:
            ok = False
        if ok:
            self.edit_add.setText('')
            self._session_add_count += 1
            self._load_thread(tid)
            if self._session_add_count >= 80:
                QMessageBox.information(self, '提醒', '本次记录较多，建议尽快新开对话，并使用“续聊提示词”继续。')

    def _add_link(self):
        tid = str(self._current_thread_id or '').strip()
        if not tid:
            return
        fp = str(self.edit_file.text() or '').strip()
        lr = str(self.edit_line.text() or '').strip()
        if not fp:
            return
        ls, le = 0, 0
        if '-' in lr:
            try:
                a, b = lr.split('-', 1)
                ls = int(a.strip() or 0)
                le = int(b.strip() or 0)
            except Exception:
                ls, le = 0, 0
        else:
            try:
                ls = int(lr.strip() or 0)
                le = int(lr.strip() or 0)
            except Exception:
                ls, le = 0, 0
        ok = False
        try:
            if self.issue_store is not None:
                ok = bool(self.issue_store.add_link(thread_id=tid, file_path=fp, line_start=ls, line_end=le, note=''))
        except Exception:
            ok = False
        if ok:
            self.edit_file.setText('')
            self.edit_line.setText('')
            self._load_thread(tid)

    def _mark_solved(self):
        tid = str(self._current_thread_id or '').strip()
        if not tid:
            return
        try:
            if self.issue_store is not None:
                self.issue_store.update_status(thread_id=tid, status='solved')
                self.issue_store.add_entry(thread_id=tid, content='已标记 solved', entry_type='done')
        except Exception:
            pass
        self.refresh()
        self._load_thread(tid)

    def _export_zip(self):
        if self.issue_store is None:
            return
        out_dir = ''
        try:
            opt = QFileDialog.ShowDirsOnly | QFileDialog.DontUseNativeDialog
            out_dir = QFileDialog.getExistingDirectory(self, '选择导出目录', self.issue_store.root_dir, options=opt)
        except Exception:
            out_dir = self.issue_store.root_dir
        if not out_dir:
            return
        include_source = bool(self.chk_source.isChecked())
        try:
            zp = self.issue_store.export_zip(out_dir=out_dir, include_source=include_source, project_root=self.project_root)
            QMessageBox.information(self, '成功', f'已导出: {zp}')
        except Exception as e:
            QMessageBox.warning(self, '失败', f'导出失败: {e}')

    def _create_snapshot(self):
        tid = str(self._current_thread_id or '').strip()
        if not tid:
            try:
                QMessageBox.information(self, '提示', '请先选择一个问题。')
            except Exception:
                pass
            return
        if self.issue_store is None:
            return

        kw, ok = QInputDialog.getText(self, '保存版本点', '关键词（用于检索，可选）:', text='')
        if not ok:
            return
        sm, ok2 = QInputDialog.getMultiLineText(self, '保存版本点', '摘要（可选，例如：修复了什么）:', '')
        if not ok2:
            return

        sid = ''
        try:
            sid = self.issue_store.create_snapshot(
                thread_id=tid,
                project_root=self.project_root,
                keywords=str(kw or '').strip(),
                summary=str(sm or '').strip(),
            )
        except Exception:
            sid = ''

        if not sid:
            try:
                QMessageBox.warning(self, '失败', '保存版本点失败：请先在本问题中“关联文件”，否则没有可备份的文件。')
            except Exception:
                pass
            return

        try:
            self.issue_store.add_entry(thread_id=tid, content=f"版本点已保存: {sid} 关键词={str(kw or '').strip()} 摘要={str(sm or '').strip()}", entry_type='snapshot')
        except Exception:
            pass
        try:
            QMessageBox.information(self, '成功', f'版本点已保存: {sid}\n备份目录: {getattr(self.issue_store, "snapshots_dir", "")})')
        except Exception:
            pass
        try:
            self._auto_speak('版本点已保存。')
        except Exception:
            pass
        try:
            self._load_thread(tid)
        except Exception:
            pass

    def _restore_snapshot(self):
        tid = str(self._current_thread_id or '').strip()
        if not tid:
            try:
                QMessageBox.information(self, '提示', '请先选择一个问题。')
            except Exception:
                pass
            return
        if self.issue_store is None:
            return

        q, ok = QInputDialog.getText(self, '还原版本点', '输入关键词/摘要/版本点ID用于筛选（可空）:', text='')
        if not ok:
            return

        try:
            snaps = self.issue_store.list_snapshots(thread_id=tid, query=str(q or '').strip(), limit=200) or []
        except Exception:
            snaps = []
        if not snaps:
            try:
                QMessageBox.information(self, '提示', '没有找到匹配的版本点。')
            except Exception:
                pass
            return

        items = []
        id_map = {}
        for s in snaps:
            sid = str(s.get('snapshot_id') or '').strip()
            when = str(s.get('created_at') or '').strip()
            kw = str(s.get('keywords') or '').strip()
            sm = str(s.get('summary') or '').strip()
            label = f"{when} | {sid} | {kw} | {sm}".strip()
            items.append(label)
            id_map[label] = sid

        sel, ok2 = QInputDialog.getItem(self, '选择要还原的版本点', '版本点列表：', items, 0, False)
        if not ok2:
            return
        sid = id_map.get(sel, '')
        if not sid:
            return

        try:
            ok_restore = bool(self.issue_store.restore_snapshot(snapshot_id=sid))
        except Exception:
            ok_restore = False
        if not ok_restore:
            try:
                QMessageBox.warning(self, '失败', '还原失败：请确认备份文件存在，且你有文件写入权限。')
            except Exception:
                pass
            return

        try:
            self.issue_store.add_entry(thread_id=tid, content=f"已还原版本点: {sid}", entry_type='restore')
        except Exception:
            pass
        try:
            QMessageBox.information(self, '成功', f'已还原版本点: {sid}\n（已自动生成一份还原前安全备份）')
        except Exception:
            pass
        try:
            self._auto_speak('已还原版本点。')
        except Exception:
            pass

    def _open_folder(self):
        if self.issue_store is None:
            return
        p = getattr(self.issue_store, 'store_dir', '')
        if not p:
            return
        try:
            os.startfile(p)
        except Exception:
            pass

    def _copy_continue_prompt(self):
        try:
            txt = self.get_continue_prompt()
        except Exception:
            txt = ''
        if not txt:
            return
        try:
            QApplication.clipboard().setText(txt)
        except Exception:
            pass
        try:
            QMessageBox.information(self, '已复制', '续聊提示词已复制到剪贴板。新开对话后直接粘贴第一条即可。')
        except Exception:
            pass

    def get_continue_prompt(self) -> str:
        tid = str(self._current_thread_id or '').strip()
        if not tid:
            return ''
        try:
            th = self.issue_store.get_thread(tid) if self.issue_store is not None else None
        except Exception:
            th = None
        if not th:
            return ''
        try:
            ents = self.issue_store.list_entries(tid) if self.issue_store is not None else []
        except Exception:
            ents = []
        try:
            links = self.issue_store.list_links(tid) if self.issue_store is not None else []
        except Exception:
            links = []

        parts = []
        parts.append('请继续帮我处理下面这个问题（这是续聊摘要，请直接开始定位和修改）：')
        parts.append('')
        parts.append(f"问题ID: {tid}")
        parts.append(f"标题: {th.get('title')}")
        parts.append(f"状态: {th.get('status')}")
        tg = str(th.get('tags') or '').strip()
        if tg:
            parts.append(f"标签: {tg}")
        parts.append('')
        parts.append('原话/描述:')
        parts.append(str(th.get('description') or ''))
        parts.append('')
        if links:
            parts.append('关联文件:')
            for lk in links:
                parts.append(f"- {lk.get('file_path')}:{lk.get('line_start')}-{lk.get('line_end')} {lk.get('note') or ''}".strip())
            parts.append('')
        if ents:
            parts.append('进展记录（最近20条）:')
            for e in ents[-20:]:
                parts.append(f"- [{e.get('created_at')}] ({e.get('type')}) {e.get('content')}")
        return '\n'.join(parts)
