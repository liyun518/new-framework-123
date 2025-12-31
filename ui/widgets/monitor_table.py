# -*- coding: utf-8 -*-
"""
监控触发持仓表格 - 显示达到监控阈值的锁仓币对及其K线趋势信息
"""

from PyQt5.QtWidgets import (QTableWidget, QTableWidgetItem, QHeaderView,
                             QWidget, QHBoxLayout, QLabel, QVBoxLayout, QCheckBox)
from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont


class MonitorTable(QTableWidget):
    """监控触发持仓表格"""
    
    symbol_clicked = pyqtSignal(str)
    
    COLUMNS = [
        ("选", 36),
        ("币对", 70),
        ("方向盈亏", 80),
        ("ZD 5m", 62),
        ("ZD 15m", 62),
        ("ZD 30m", 62),
        ("ZD 4H", 62),
        ("ZD 1H", 62),
        ("ZD 日", 62),
        ("震荡%", 62),
        ("达标", 52),
        ("建议", 64),
        ("趋势位置", 60),
    ]
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self._setup_table()
        self._monitored_data = {}
        self._selected_symbols = set()
        
    def _setup_table(self):
        """设置表格"""
        self.setColumnCount(len(self.COLUMNS))
        self.setHorizontalHeaderLabels([col[0] for col in self.COLUMNS])

        # DPI自适应：在高分辨率屏幕上放大字体
        scale = 1.0
        try:
            from PyQt5.QtWidgets import QApplication
            scr = QApplication.primaryScreen()
            if scr is not None:
                dpi = float(scr.logicalDotsPerInch() or 96.0)
                scale = max(1.0, min(1.8, dpi / 96.0))
        except Exception:
            scale = 1.0
        base_font = max(10, int(round(11 * scale)))
        chip_font = max(10, int(round(11 * scale)))
        row_h = max(32, int(round(36 * scale)))
        header_h = max(28, int(round(32 * scale)))
        
        header = self.horizontalHeader()
        for i, (_, width) in enumerate(self.COLUMNS):
            if i == 1:
                # 币对列：优先保证完整显示
                self.setColumnWidth(i, 140)
                header.setSectionResizeMode(i, QHeaderView.Stretch)
            elif i == len(self.COLUMNS) - 1:
                # 趋势位置：固定，避免占用过多宽度
                self.setColumnWidth(i, 80)
                header.setSectionResizeMode(i, QHeaderView.Fixed)
            else:
                self.setColumnWidth(i, width)
                header.setSectionResizeMode(i, QHeaderView.Fixed)
        
        self.verticalHeader().setVisible(False)
        self.setSelectionBehavior(QTableWidget.SelectRows)
        self.setSelectionMode(QTableWidget.SingleSelection)
        try:
            self.setEditTriggers(QTableWidget.NoEditTriggers)
        except Exception:
            pass
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        
        self.setStyleSheet("""
            QTableWidget {
                background-color: #FFFFFF;
                border: 1px solid #E6E8EC;
                border-radius: 8px;
                gridline-color: #f0f2f5;
                font-size: %dpx;
            }
            QTableWidget::item {
                padding: 2px 6px;
                border-bottom: 1px solid #f0f2f5;
                font-size: %dpx;
            }
            QHeaderView::section {
                background-color: #f7f8fb;
                color: #6B7280;
                font-size: %dpx;
                font-weight: bold;
                padding: 6px 8px;
                border: none;
                border-bottom: 1px solid #E6E8EC;
            }
        """ % (base_font, base_font, base_font))

        try:
            self.setFont(QFont("Segoe UI", base_font))
            header_font = QFont("Segoe UI", base_font)
            header_font.setBold(True)
            self.horizontalHeader().setFont(header_font)
        except Exception:
            pass
        
        # 设置行高和表头高度
        self.verticalHeader().setDefaultSectionSize(row_h)
        self.horizontalHeader().setFixedHeight(header_h)
        
        self.cellClicked.connect(self._on_cell_clicked)
    
    def _on_cell_clicked(self, row, col):
        """单元格点击"""
        symbol_item = self.item(row, 1)
        if symbol_item:
            self.symbol_clicked.emit(symbol_item.text())

    def get_selected_symbols(self) -> set:
        try:
            return set(self._selected_symbols or set())
        except Exception:
            return set()

    def clear_selection_state(self):
        try:
            self._selected_symbols = set()
        except Exception:
            pass

    def set_selected_symbols(self, symbols: set):
        try:
            self._selected_symbols = set([str(s).upper() for s in (symbols or set())])
        except Exception:
            self._selected_symbols = set()
    
    def update_monitored_positions(self, monitored_data: dict):
        """
        更新监控数据
        
        Args:
            monitored_data: {
                symbol: {
                    'long_pnl': float,
                    'short_pnl': float,
                    'kline_1h': {'long': float, 'short': float},
                    'kline_4h': {'long': float, 'short': float},
                    'kline_1d': {'long': float, 'short': float},
                    'kline_1w': {'long': float, 'short': float},
                    'trend_position': str,  # '高点', '中间', '底部', '破高', '破底'
                }
            }
        """
        self._monitored_data = monitored_data or {}
        self.setRowCount(len(self._monitored_data))
        
        for row, (symbol, data) in enumerate(self._monitored_data.items()):
            self._set_row_data(row, symbol, data)
    
    def _set_row_data(self, row: int, symbol: str, data: dict):
        """设置行数据"""
        sym_u = str(symbol or "").upper()

        try:
            p0 = self.viewport()
        except Exception:
            p0 = self

        # 勾选框
        cb = QCheckBox()
        cb.setChecked(sym_u in (self._selected_symbols or set()))
        cb.setFocusPolicy(Qt.NoFocus)
        cb.stateChanged.connect(lambda _s, _sym=sym_u: self._on_checkbox_changed(_sym, _s))
        cb_wrap = QWidget(p0)
        cb_layout = QHBoxLayout(cb_wrap)
        cb_layout.setContentsMargins(0, 0, 0, 0)
        cb_layout.setSpacing(0)
        cb_layout.addStretch()
        cb_layout.addWidget(cb)
        cb_layout.addStretch()
        self.setCellWidget(row, 0, cb_wrap)

        # 币对（字体大小与左边持仓表一致）
        symbol_item = QTableWidgetItem(symbol)
        try:
            symbol_item.setToolTip(symbol)
        except Exception:
            pass
        try:
            symbol_item.setFont(QFont("Segoe UI", self.font().pointSize()))
        except Exception:
            pass
        # 达标高亮（黄色）：由上层传入 meet_criteria=True
        try:
            if data.get('meet_criteria', False):
                symbol_item.setForeground(QColor("#F59E0B"))
                try:
                    f = symbol_item.font()
                    f.setBold(True)
                    symbol_item.setFont(f)
                except Exception:
                    pass
        except Exception:
            pass

        self.setItem(row, 1, symbol_item)
        
        # 方向盈亏
        pnl_widget = self._create_trend_pair_widget(
            data.get('long_pnl', 0),
            data.get('short_pnl', 0)
        )
        self.setCellWidget(row, 2, pnl_widget)
        
        # ZD 信号列（5m/15m/30m/4h/1h/日）
        zd_keys = ['zd_5m', 'zd_15m', 'zd_30m', 'zd_4h', 'zd_1h', 'zd_1d']
        for i, k in enumerate(zd_keys):
            sig = str(data.get(k, '') or '—')
            w = self._create_signal_chip(sig)
            self.setCellWidget(row, 3 + i, w)

        # 震荡%（diff/price）
        rp = data.get('zd_range_pct', None)
        self.setCellWidget(row, 8, self._create_range_chip(rp))

        # 达标
        self.setCellWidget(row, 9, self._create_pass_chip(bool(data.get('meet_criteria', False))))

        # 建议：平多/平空
        adv = str(data.get('advice', '') or '—')
        self.setCellWidget(row, 10, self._create_advice_chip(adv))
        
        # 趋势位置
        position = data.get('trend_position', '中间')
        position_widget = self._create_position_chip(position)
        self.setCellWidget(row, 11, position_widget)
        
        self.setRowHeight(row, 32)

    def _on_checkbox_changed(self, symbol: str, state: int):
        try:
            if state == Qt.Checked:
                self._selected_symbols.add(str(symbol).upper())
            else:
                self._selected_symbols.discard(str(symbol).upper())
        except Exception:
            pass

    def _create_signal_chip(self, signal: str) -> QWidget:
        try:
            p0 = self.viewport()
        except Exception:
            p0 = self
        widget = QWidget(p0)
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(2, 2, 2, 2)
        label = QLabel(signal)
        label.setAlignment(Qt.AlignCenter)
        fz = max(10, self.font().pointSize())
        if signal == '看多':
            style = """
                QLabel {
                    background-color: rgba(22, 163, 74, 0.1);
                    border: 1px solid rgba(22, 163, 74, 0.25);
                    color: #16A34A;
                    border-radius: 999px;
                    padding: 2px 8px;
                    font-size: %dpx;
                    font-weight: bold;
                }
            """ % (fz,)
        elif signal == '看空':
            style = """
                QLabel {
                    background-color: rgba(220, 38, 38, 0.1);
                    border: 1px solid rgba(220, 38, 38, 0.25);
                    color: #DC2626;
                    border-radius: 999px;
                    padding: 2px 8px;
                    font-size: %dpx;
                    font-weight: bold;
                }
            """ % (fz,)
        else:
            style = """
                QLabel {
                    background-color: #f7f8fb;
                    border: 1px solid #E6E8EC;
                    color: #6B7280;
                    border-radius: 999px;
                    padding: 2px 8px;
                    font-size: %dpx;
                    font-weight: bold;
                }
            """ % (fz,)
        label.setStyleSheet(style)
        layout.addWidget(label)
        return widget

    def _create_advice_chip(self, advice: str) -> QWidget:
        try:
            p0 = self.viewport()
        except Exception:
            p0 = self
        widget = QWidget(p0)
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(2, 2, 2, 2)
        label = QLabel(advice)
        label.setAlignment(Qt.AlignCenter)
        fz = max(10, self.font().pointSize())
        if advice in ('平多', '平空'):
            style = """
                QLabel {
                    background-color: #EEF2FF;
                    border: 1px solid #C7D2FE;
                    color: #3730A3;
                    border-radius: 999px;
                    padding: 2px 8px;
                    font-size: %dpx;
                    font-weight: bold;
                }
            """ % (fz,)
        else:
            style = """
                QLabel {
                    background-color: #f7f8fb;
                    border: 1px solid #E6E8EC;
                    color: #6B7280;
                    border-radius: 999px;
                    padding: 2px 8px;
                    font-size: %dpx;
                    font-weight: bold;
                }
            """ % (fz,)
        label.setStyleSheet(style)
        layout.addWidget(label)
        return widget

    def _create_range_chip(self, range_pct: float) -> QWidget:
        try:
            p0 = self.viewport()
        except Exception:
            p0 = self
        widget = QWidget(p0)
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(2, 2, 2, 2)
        if range_pct is None:
            txt = '—'
        else:
            try:
                txt = f"{float(range_pct) * 100:.2f}%"
            except Exception:
                txt = '—'
        label = QLabel(txt)
        label.setAlignment(Qt.AlignCenter)
        fz = max(10, self.font().pointSize())
        label.setStyleSheet(
            """
                QLabel {
                    background-color: #f7f8fb;
                    border: 1px solid #E6E8EC;
                    color: #374151;
                    border-radius: 999px;
                    padding: 2px 8px;
                    font-size: %dpx;
                    font-weight: bold;
                    font-family: ui-monospace, Consolas, monospace;
                }
            """ % (fz,)
        )
        layout.addWidget(label)
        return widget

    def _create_pass_chip(self, ok: bool) -> QWidget:
        try:
            p0 = self.viewport()
        except Exception:
            p0 = self
        widget = QWidget(p0)
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(2, 2, 2, 2)
        label = QLabel('OK' if ok else '—')
        label.setAlignment(Qt.AlignCenter)
        fz = max(10, self.font().pointSize())
        if ok:
            style = """
                QLabel {
                    background-color: #FFFBEB;
                    border: 1px solid #FCD34D;
                    color: #B45309;
                    border-radius: 999px;
                    padding: 2px 8px;
                    font-size: %dpx;
                    font-weight: bold;
                }
            """ % (fz,)
        else:
            style = """
                QLabel {
                    background-color: #f7f8fb;
                    border: 1px solid #E6E8EC;
                    color: #6B7280;
                    border-radius: 999px;
                    padding: 2px 8px;
                    font-size: %dpx;
                    font-weight: bold;
                }
            """ % (fz,)
        label.setStyleSheet(style)
        layout.addWidget(label)
        return widget
    
    def _create_trend_pair_widget(self, long_val: float, short_val: float) -> QWidget:
        """创建趋势对显示组件"""
        try:
            p0 = self.viewport()
        except Exception:
            p0 = self
        widget = QWidget(p0)
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.setSpacing(1)
        
        # 多头值
        long_label = QLabel(f"{long_val:.4g}" if long_val else "—")
        long_label.setStyleSheet("""
            QLabel {
                background-color: rgba(22, 163, 74, 0.1);
                border: 1px solid rgba(22, 163, 74, 0.25);
                border-radius: 999px;
                padding: 1px 6px;
                font-size: %dpx;
                font-weight: bold;
                color: #16A34A;
                font-family: ui-monospace, Consolas, monospace;
            }
        """ % (max(10, self.font().pointSize() - 1),))
        long_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(long_label)
        
        # 空头值
        short_label = QLabel(f"{short_val:.4g}" if short_val else "—")
        short_label.setStyleSheet("""
            QLabel {
                background-color: rgba(220, 38, 38, 0.1);
                border: 1px solid rgba(220, 38, 38, 0.25);
                border-radius: 999px;
                padding: 1px 6px;
                font-size: %dpx;
                font-weight: bold;
                color: #DC2626;
                font-family: ui-monospace, Consolas, monospace;
            }
        """ % (max(10, self.font().pointSize() - 1),))
        short_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(short_label)
        
        return widget
    
    def _create_position_chip(self, position: str) -> QWidget:
        """创建趋势位置标签"""
        try:
            p0 = self.viewport()
        except Exception:
            p0 = self
        widget = QWidget(p0)
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(2, 2, 2, 2)
        
        label = QLabel(position)
        label.setAlignment(Qt.AlignCenter)
        
        # 根据位置设置不同样式
        fz = max(10, self.font().pointSize())
        if position == '高点':
            style = """
                QLabel {
                    background-color: #eef2ff;
                    border: 1px solid #c7d2fe;
                    color: #3730a3;
                    border-radius: 999px;
                    padding: 2px 8px;
                    font-size: %dpx;
                    font-weight: bold;
                }
            """ % (fz,)
        elif position == '底部':
            style = """
                QLabel {
                    background-color: #fff7ed;
                    border: 1px solid #fcd9a5;
                    color: #b45309;
                    border-radius: 999px;
                    padding: 2px 8px;
                    font-size: %dpx;
                    font-weight: bold;
                }
            """ % (fz,)
        elif position in ('破高', '破底'):
            style = """
                QLabel {
                    background-color: #fef2f2;
                    border: 1px solid #fecaca;
                    color: #dc2626;
                    border-radius: 999px;
                    padding: 2px 8px;
                    font-size: %dpx;
                    font-weight: bold;
                }
            """ % (fz,)
        else:  # 中间
            style = """
                QLabel {
                    background-color: #f7f8fb;
                    border: 1px solid #E6E8EC;
                    color: #6B7280;
                    border-radius: 999px;
                    padding: 2px 8px;
                    font-size: %dpx;
                    font-weight: bold;
                }
            """ % (fz,)
        
        label.setStyleSheet(style)
        layout.addWidget(label)
        
        return widget
    
    def get_monitored_count(self) -> int:
        """获取监控数量"""
        return len(self._monitored_data)
    
    def clear_data(self):
        """清空数据"""
        self._monitored_data = {}
        self.setRowCount(0)


def calculate_trend_position(current_price: float, support: float, resistance: float) -> str:
    """
    计算趋势位置
    
    Args:
        current_price: 当前价格
        support: 支撑位
        resistance: 压力位
    
    Returns:
        趋势位置: '高点', '中间', '底部', '破高', '破底'
    """
    if resistance <= support or resistance <= 0:
        return '中间'
    
    price_range = resistance - support
    
    # 突破压力位
    if current_price > resistance:
        return '破高'
    
    # 跌破支撑位
    if current_price < support:
        return '破底'
    
    # 计算相对位置百分比
    position_pct = (current_price - support) / price_range * 100
    
    # 临近压力位80%以上为高点
    if position_pct >= 80:
        return '高点'
    
    # 临近支撑位20%以下为底部
    if position_pct <= 20:
        return '底部'
    
    # 中间位置20%-80%
    return '中间'
