# -*- coding: utf-8 -*-

import json
import time
from datetime import datetime

from PyQt5.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QLineEdit,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QHeaderView,
)
from PyQt5.QtCore import Qt, QTimer


class HttpTraceViewer(QWidget):
    def __init__(self, trace_provider=None, clear_provider=None, parent=None):
        super().__init__(parent)
        self._trace_provider = trace_provider
        self._clear_provider = clear_provider
        self._traces = []
        self._haystacks = []
        self._filtered_traces = []
        self._loaded_once = False
        self._max_rows = 500
        self._apply_timer = QTimer(self)
        self._apply_timer.setSingleShot(True)
        self._apply_timer.timeout.connect(self._apply_filter_now)
        self._detail_timer = QTimer(self)
        self._detail_timer.setSingleShot(True)
        self._detail_timer.timeout.connect(self._render_selected_detail)
        self._selected_row = None
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        top_bar = QHBoxLayout()
        top_bar.setContentsMargins(0, 0, 0, 0)
        top_bar.setSpacing(6)

        self.txt_filter = QLineEdit()
        self.txt_filter.setPlaceholderText("过滤：symbol / endpoint / code / msg")
        self.txt_filter.textChanged.connect(self._apply_filter)

        self.btn_refresh = QPushButton("刷新")
        self.btn_refresh.clicked.connect(lambda: self.refresh(force=True))

        self.btn_test = QPushButton("测试")
        self.btn_test.clicked.connect(self._emit_test_trace)

        self.btn_clear = QPushButton("清空")
        self.btn_clear.clicked.connect(self.clear)

        top_bar.addWidget(self.txt_filter, 1)
        top_bar.addWidget(self.btn_refresh)
        top_bar.addWidget(self.btn_test)
        top_bar.addWidget(self.btn_clear)
        layout.addLayout(top_bar)

        splitter = QSplitter(Qt.Horizontal)

        self.table = QTableWidget()
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(["时间", "方法", "端点", "状态", "耗时ms"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._on_select)

        self.detail = QTextEdit()
        self.detail.setReadOnly(True)

        splitter.addWidget(self.table)
        splitter.addWidget(self.detail)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)

        layout.addWidget(splitter, 1)

        # 默认不自动加载，避免打开页面就卡死
        self.table.setRowCount(0)
        try:
            self.detail.setPlainText("点击【刷新】加载最近HTTP截包（默认仅加载最近120条）。")
        except Exception:
            pass

    def _emit_test_trace(self):
        try:
            from api.signed_requests import add_http_trace
        except Exception:
            add_http_trace = None
        try:
            if add_http_trace is not None:
                add_http_trace({
                    'ts': float(time.time()),
                    'method': 'TEST',
                    'endpoint': '/TEST_TRACE',
                    'status': 0,
                    'elapsed_ms': 0,
                    'params': {
                        'ping': 1,
                    },
                    'body': 'test',
                })
        except Exception:
            pass
        try:
            self.refresh(force=True)
        except Exception:
            pass

    def refresh(self, force: bool = False):
        provider = self._trace_provider
        if provider is None:
            return

        # 懒加载：打开页面时不自动加载，必须用户手动点刷新
        if not force and not self._loaded_once:
            return

        try:
            traces = provider() or []
        except Exception:
            traces = []

        # 默认仅加载最近N条，避免渲染过多行导致卡顿
        try:
            max_rows = int(self._max_rows or 120)
        except Exception:
            max_rows = 120
        if max_rows > 0:
            try:
                traces = list(traces)[-max_rows:]
            except Exception:
                pass

        self._traces = traces
        self._loaded_once = True
        # 注意：不要在主线程对全部trace做json.dumps（进入页面会卡死）
        self._haystacks = []
        self._apply_filter()

    def clear(self):
        if self._clear_provider is not None:
            try:
                self._clear_provider()
            except Exception:
                pass
        self._traces = []
        self._haystacks = []
        self._filtered_traces = []
        self.table.setRowCount(0)
        self.detail.clear()
        self._loaded_once = False
        try:
            self.detail.setPlainText("点击【刷新】加载最近HTTP截包（默认仅加载最近120条）。")
        except Exception:
            pass

    def _apply_filter(self):
        try:
            if self._apply_timer.isActive():
                self._apply_timer.stop()
            # 轻微节流，避免每个按键都重绘table
            self._apply_timer.start(180)
        except Exception:
            self._apply_filter_now()

    def _apply_filter_now(self):
        text = (self.txt_filter.text() or "").strip().lower()
        traces = self._traces or []
        if not text:
            self._filtered_traces = list(traces)
            self._render_table(self._filtered_traces)
            return

        filtered = []
        try:
            hs = self._haystacks
            if not (hs and len(hs) == len(traces)):
                hs = [self._make_haystack(t) for t in traces]
                self._haystacks = hs
            for i, t in enumerate(traces):
                if text in (hs[i] or ''):
                    filtered.append(t)
        except Exception:
            filtered = []

        self._filtered_traces = filtered
        self._render_table(filtered)

    def _render_table(self, traces):
        # 批量渲染：避免每次setItem触发重绘/selection回调导致卡死
        try:
            self.table.setUpdatesEnabled(False)
            self.table.blockSignals(True)

            self.table.setRowCount(len(traces))
            for row, t in enumerate(traces):
                ts = t.get("ts")
                if isinstance(ts, (int, float)):
                    ts_text = datetime.fromtimestamp(ts).strftime("%H:%M:%S")
                else:
                    ts_text = str(ts or "")

                method = str(t.get("method") or "")
                endpoint = str(t.get("endpoint") or t.get("url") or "")
                status = t.get("status")
                if status is None:
                    status = t.get("code")
                status_text = str(status) if status is not None else ""
                elapsed_ms = t.get("elapsed_ms")
                elapsed_text = str(elapsed_ms) if elapsed_ms is not None else ""

                self.table.setItem(row, 0, QTableWidgetItem(ts_text))
                self.table.setItem(row, 1, QTableWidgetItem(method))
                self.table.setItem(row, 2, QTableWidgetItem(endpoint))
                self.table.setItem(row, 3, QTableWidgetItem(status_text))
                self.table.setItem(row, 4, QTableWidgetItem(elapsed_text))
        finally:
            try:
                self.table.blockSignals(False)
            except Exception:
                pass
            try:
                self.table.setUpdatesEnabled(True)
            except Exception:
                pass

        # 不要默认选中第一行（会触发_detail渲染json.dumps，页面切换时容易卡死）
        if not traces:
            self.detail.clear()

    def _on_select(self):
        try:
            rows = self.table.selectionModel().selectedRows()
            if not rows:
                self._selected_row = None
                return
            self._selected_row = rows[0].row()
            # 延迟渲染详情：让UI先响应滚动/切换，避免同步json.dumps卡主线程
            if self._detail_timer.isActive():
                self._detail_timer.stop()
            self._detail_timer.start(60)
        except Exception:
            return

    def _render_selected_detail(self):
        try:
            row = self._selected_row
            if row is None:
                return
            traces = self._filtered_traces if isinstance(self._filtered_traces, list) else (self._traces or [])
            if not (0 <= int(row) < len(traces)):
                return
            t = traces[int(row)]

            # 避免对异常大的字段做漂亮缩进（仍保留可读性）
            try:
                body = t.get('body')
                if isinstance(body, str) and len(body) > 1200:
                    t = dict(t)
                    t['body'] = body[:1200]
            except Exception:
                pass

            self.detail.setPlainText(json.dumps(t, ensure_ascii=False, indent=2, default=str))
        except Exception:
            return

    def _make_haystack(self, t) -> str:
        try:
            if not isinstance(t, dict):
                return str(t).lower()
            parts = []
            for k in ("method", "endpoint", "url", "status", "code"):
                try:
                    v = t.get(k)
                    if v is None:
                        continue
                    parts.append(str(v))
                except Exception:
                    continue
            try:
                p = t.get('params')
                if isinstance(p, dict) and p:
                    parts.append(json.dumps(p, ensure_ascii=False, default=str))
            except Exception:
                pass
            try:
                msg = t.get('msg')
                if msg:
                    parts.append(str(msg))
            except Exception:
                pass
            try:
                b = t.get('body')
                if isinstance(b, str) and b:
                    parts.append(b[:300])
            except Exception:
                pass
            return (" ".join(parts)).lower()
        except Exception:
            return ""
