from __future__ import annotations

import re
import threading
import time
from typing import Dict, List, Optional, Tuple

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QColor, QFont
from PyQt5.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from api.signed_requests import fast_post, signed_get
from core.precision_manager import PrecisionManager
from core.session_manager import SessionManager
from utils.helpers import fix_symbol, safe_float


class _OneUSettingsDialog(QDialog):
    def __init__(self, settings: dict, parent=None):
        super().__init__(parent)
        self._settings = settings

        self.setWindowTitle("1U高杠杆补仓版 - 参数设置")
        self.setMinimumWidth(420)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        row1 = QHBoxLayout()
        row1.addWidget(QLabel("自动下单金额"))
        self.spin_auto_order_amount = QDoubleSpinBox()
        self.spin_auto_order_amount.setRange(0.1, 1000.0)
        self.spin_auto_order_amount.setDecimals(2)
        self.spin_auto_order_amount.setValue(float(settings.get("auto_order_amount", 1.0) or 1.0))
        self.spin_auto_order_amount.setSuffix(" U")
        self.spin_auto_order_amount.setFixedWidth(120)
        row1.addWidget(self.spin_auto_order_amount)
        row1.addStretch()
        root.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("自动平仓盈利金额"))
        self.spin_auto_close_profit = QDoubleSpinBox()
        self.spin_auto_close_profit.setRange(0.1, 1000.0)
        self.spin_auto_close_profit.setDecimals(2)
        self.spin_auto_close_profit.setValue(float(settings.get("auto_close_profit", 2.0) or 2.0))
        self.spin_auto_close_profit.setSuffix(" U")
        self.spin_auto_close_profit.setFixedWidth(120)
        row2.addWidget(self.spin_auto_close_profit)
        row2.addStretch()
        root.addLayout(row2)

        row3 = QHBoxLayout()
        row3.addWidget(QLabel("杠杆"))
        self.spin_leverage = QSpinBox()
        self.spin_leverage.setRange(1, 125)
        self.spin_leverage.setValue(int(settings.get("leverage", 50) or 50))
        self.spin_leverage.setFixedWidth(120)
        row3.addWidget(self.spin_leverage)
        row3.addStretch()
        root.addLayout(row3)

        row4 = QHBoxLayout()
        row4.addWidget(QLabel("限价偏移"))
        self.spin_limit_offset_bps = QDoubleSpinBox()
        self.spin_limit_offset_bps.setRange(0.0, 50.0)
        self.spin_limit_offset_bps.setDecimals(2)
        self.spin_limit_offset_bps.setValue(float(settings.get("limit_offset_bps", 2.0) or 2.0))
        self.spin_limit_offset_bps.setSuffix(" bps")
        self.spin_limit_offset_bps.setFixedWidth(120)
        row4.addWidget(self.spin_limit_offset_bps)
        row4.addStretch()
        root.addLayout(row4)

        row5 = QHBoxLayout()
        row5.addWidget(QLabel("背离K线根数"))
        self.spin_div_kline_limit = QSpinBox()
        self.spin_div_kline_limit.setRange(50, 1000)
        self.spin_div_kline_limit.setSingleStep(10)
        self.spin_div_kline_limit.setValue(int(settings.get("divergence_kline_limit", 260) or 260))
        self.spin_div_kline_limit.setFixedWidth(120)
        row5.addWidget(self.spin_div_kline_limit)
        row5.addStretch()
        root.addLayout(row5)

        row6 = QHBoxLayout()
        self.chk_continue_after_auto_close = QCheckBox("自动平仓后继续对该币自动下单")
        self.chk_continue_after_auto_close.setChecked(bool(settings.get("continue_after_auto_close", True)))
        row6.addWidget(self.chk_continue_after_auto_close)
        row6.addStretch()
        root.addLayout(row6)

        row7 = QHBoxLayout()
        row7.addWidget(QLabel("自动补仓亏损步进"))
        self.spin_auto_add_step = QDoubleSpinBox()
        self.spin_auto_add_step.setRange(0.1, 10000.0)
        self.spin_auto_add_step.setDecimals(2)
        self.spin_auto_add_step.setValue(float(settings.get("auto_add_step_u", 20.0) or 20.0))
        self.spin_auto_add_step.setSuffix(" U")
        self.spin_auto_add_step.setFixedWidth(120)
        row7.addWidget(self.spin_auto_add_step)
        row7.addStretch()
        root.addLayout(row7)

        btns = QHBoxLayout()
        btns.addStretch()
        btn_save = QPushButton("保存")
        btn_cancel = QPushButton("取消")
        btn_save.clicked.connect(self.accept)
        btn_cancel.clicked.connect(self.reject)
        btns.addWidget(btn_save)
        btns.addWidget(btn_cancel)
        root.addLayout(btns)

    def get_settings(self) -> dict:
        s = dict(self._settings or {})
        s["auto_order_amount"] = float(self.spin_auto_order_amount.value())
        s["auto_close_profit"] = float(self.spin_auto_close_profit.value())
        s["leverage"] = int(self.spin_leverage.value())
        s["limit_offset_bps"] = float(self.spin_limit_offset_bps.value())
        s["divergence_kline_limit"] = int(self.spin_div_kline_limit.value())
        s["continue_after_auto_close"] = bool(self.chk_continue_after_auto_close.isChecked())
        s["auto_add_step_u"] = float(self.spin_auto_add_step.value())
        return s


class OneULeverageRebalanceWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._parent = parent

        self._settings: Dict = {
            "auto_order_amount": 1.0,
            "auto_close_profit": 2.0,
            "leverage": 50,
            "limit_offset_bps": 2.0,
            "divergence_timeframe": "4h",
            "divergence_kline_limit": 260,
            "continue_after_auto_close": True,
            "auto_add_step_u": 20.0,
            "auto_order_disabled_symbols": [],
            "allow_long": True,
            "allow_short": True,
        }

        self._auto_add_state: Dict[Tuple[str, str], int] = {}
        self._last_action_ts: Dict[Tuple[str, str, str], float] = {}

        self._divergence_analyzer = None
        self._div_signal_history: Dict[Tuple[str, str, str, int], float] = {}
        self._div_signal_history_ttl_sec = 6 * 3600.0

        self._last_auto_order_scan_ts = 0.0

        self._last_positions_map: Dict[Tuple[str, str], float] = {}

        self._auto_order_disabled = set()

        self._last_market_fetch_ts = 0.0
        self._market_cache: Dict[str, Dict] = {}
        self._last_symbol_signal_ts = 0.0
        self._symbol_signal_cache: Dict[str, Dict] = {}

        self._symbol_order_mark: Dict[str, Tuple[str, float]] = {}

        self._signal_scan_idx = 0

        self._div_scan_enabled = False
        self._div_scan_stop_flag = False
        self._div_scan_thread = None
        self._div_scan_lock = threading.Lock()

        self._symbol_signal_lock = threading.Lock()
        self._div_force_refresh_queue: List[str] = []

        self._div_last_log_ts = 0.0

        self._init_ui()
        self._load_settings()
        self._load_symbols()

        self._timer = QTimer()
        self._timer.timeout.connect(self._refresh_positions)
        self._timer.start(5000)

        try:
            QTimer.singleShot(0, self._refresh_positions)
        except Exception:
            pass

    def showEvent(self, event):
        try:
            super().showEvent(event)
        except Exception:
            pass
        try:
            self._start_divergence_scan(reason='show')
        except Exception:
            pass

    def hideEvent(self, event):
        try:
            super().hideEvent(event)
        except Exception:
            pass
        try:
            with self._div_scan_lock:
                self._div_scan_enabled = False
        except Exception:
            pass

    def _init_ui(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 5)

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self._build_left())
        splitter.addWidget(self._build_right())
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter)

    def _build_left(self) -> QWidget:
        w = QWidget()
        root = QVBoxLayout(w)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        header = QGroupBox("币种清单")
        header_layout = QVBoxLayout()

        row0 = QHBoxLayout()
        self.lbl_left_status = QLabel("")
        self.lbl_left_status.setStyleSheet("font-weight: bold; font-size: 13px;")
        row0.addWidget(self.lbl_left_status)
        row0.addStretch()
        btn_settings = QPushButton("⚙️ 参数")
        btn_settings.setFixedWidth(80)
        btn_settings.clicked.connect(self._open_settings)
        row0.addWidget(btn_settings)
        header_layout.addLayout(row0)

        row1 = QHBoxLayout()
        self.btn_left_select_all = QPushButton("全选")
        self.btn_left_select_all.clicked.connect(self._left_select_all)
        row1.addWidget(self.btn_left_select_all)

        self.btn_left_select_none = QPushButton("全不选")
        self.btn_left_select_none.clicked.connect(self._left_select_none)
        row1.addWidget(self.btn_left_select_none)

        self.btn_left_delete = QPushButton("删除")
        self.btn_left_delete.clicked.connect(self._left_delete_checked)
        row1.addWidget(self.btn_left_delete)

        self.btn_left_add = QPushButton("新增/粘贴")
        self.btn_left_add.clicked.connect(self._left_add_from_clipboard)
        row1.addWidget(self.btn_left_add)

        self.btn_left_limit_order = QPushButton("限价下单")
        self.btn_left_limit_order.clicked.connect(self._left_manual_limit_order)
        row1.addWidget(self.btn_left_limit_order)

        self.chk_allow_long = QCheckBox("多")
        self.chk_allow_short = QCheckBox("空")
        self.chk_allow_long.setChecked(True)
        self.chk_allow_short.setChecked(True)
        self.chk_allow_long.stateChanged.connect(self._on_order_dir_changed)
        self.chk_allow_short.stateChanged.connect(self._on_order_dir_changed)
        row1.addWidget(self.chk_allow_long)
        row1.addWidget(self.chk_allow_short)

        row1.addWidget(QLabel("周期"))
        self.combo_div_tf = QComboBox()
        self.combo_div_tf.addItems(["5m", "15m", "30m", "1h", "4h", "1d", "1w"])
        self.combo_div_tf.setCurrentText("4h")
        self.combo_div_tf.setFixedWidth(70)
        self.combo_div_tf.currentTextChanged.connect(self._on_div_tf_changed)
        row1.addWidget(self.combo_div_tf)

        self.btn_left_manual_refresh = QPushButton("手工刷新K线")
        self.btn_left_manual_refresh.setFixedWidth(110)
        self.btn_left_manual_refresh.clicked.connect(self._manual_refresh_kline_and_divergence)
        row1.addWidget(self.btn_left_manual_refresh)

        self.btn_left_auto_order = QPushButton("自动下单")
        self.btn_left_auto_order.setCheckable(True)
        self.btn_left_auto_order.toggled.connect(self._toggle_auto_order)
        row1.addWidget(self.btn_left_auto_order)

        row1.addStretch()
        header_layout.addLayout(row1)

        header.setLayout(header_layout)
        root.addWidget(header)

        self.table_symbols = QTableWidget()
        self.table_symbols.setColumnCount(6)
        self.table_symbols.setHorizontalHeaderLabels(["选", "币种", "价格", "24h%", "成交量", "背离信号"])
        self.table_symbols.setAlternatingRowColors(True)
        self.table_symbols.setStyleSheet(
            "QTableWidget { font-size: 11px; gridline-color: #ddd; }"
            "QHeaderView::section { background-color: #f5f5f5; padding: 5px; border: 1px solid #ddd; font-weight: bold; }"
        )
        try:
            self.table_symbols.verticalHeader().setVisible(False)
            self.table_symbols.horizontalHeader().setStretchLastSection(True)
            self.table_symbols.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        except Exception:
            pass
        self.table_symbols.setColumnWidth(0, 40)
        self.table_symbols.setColumnWidth(1, 90)
        self.table_symbols.setColumnWidth(2, 85)
        self.table_symbols.setColumnWidth(3, 70)
        self.table_symbols.setColumnWidth(4, 85)
        root.addWidget(self.table_symbols)

        self.lbl_left_hint = QLabel("")
        self.lbl_left_hint.setStyleSheet("color: #6b7280; font-size: 11px;")
        self.lbl_left_hint.setWordWrap(True)
        root.addWidget(self.lbl_left_hint)

        return w

    def _build_right(self) -> QWidget:
        w = QWidget()
        root = QVBoxLayout(w)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        header = QGroupBox("持仓清单")
        header_layout = QVBoxLayout()

        row0 = QHBoxLayout()
        self.lbl_position_count = QLabel("持仓: 0")
        self.lbl_total_pnl = QLabel("总盈亏: 0.00 U")
        self.lbl_total_pnl.setStyleSheet("font-weight: bold;")
        row0.addWidget(self.lbl_position_count)
        row0.addWidget(self.lbl_total_pnl)
        row0.addStretch()

        row0.addWidget(QLabel("方向"))
        self.combo_manual_side = QComboBox()
        self.combo_manual_side.addItems(["多", "空"])
        self.combo_manual_side.setFixedWidth(60)
        row0.addWidget(self.combo_manual_side)

        header_layout.addLayout(row0)

        row1 = QHBoxLayout()
        self.btn_right_select_all = QPushButton("全选")
        self.btn_right_select_all.clicked.connect(self._right_select_all)
        row1.addWidget(self.btn_right_select_all)

        self.btn_right_select_none = QPushButton("全不选")
        self.btn_right_select_none.clicked.connect(self._right_select_none)
        row1.addWidget(self.btn_right_select_none)

        self.btn_right_manual_add = QPushButton("手工补仓")
        self.btn_right_manual_add.clicked.connect(self._right_manual_add)
        row1.addWidget(self.btn_right_manual_add)

        self.btn_right_auto_add = QPushButton("自动补仓")
        self.btn_right_auto_add.setCheckable(True)
        self.btn_right_auto_add.toggled.connect(self._toggle_auto_add)
        row1.addWidget(self.btn_right_auto_add)

        self.btn_right_manual_close = QPushButton("手工平仓")
        self.btn_right_manual_close.clicked.connect(self._right_manual_close)
        row1.addWidget(self.btn_right_manual_close)

        self.btn_right_auto_close = QPushButton("自动平仓")
        self.btn_right_auto_close.setCheckable(True)
        self.btn_right_auto_close.toggled.connect(self._toggle_auto_close)
        row1.addWidget(self.btn_right_auto_close)

        row1.addStretch()
        header_layout.addLayout(row1)

        header.setLayout(header_layout)
        root.addWidget(header)

        self.table_positions = QTableWidget()
        self.table_positions.setColumnCount(10)
        self.table_positions.setHorizontalHeaderLabels(
            [
                "选",
                "币种",
                "方向",
                "数量",
                "入场价",
                "标记价",
                "盈亏(U)",
                "杠杆",
                "保证金(U)",
                "背离",
            ]
        )
        self.table_positions.setAlternatingRowColors(True)
        self.table_positions.setStyleSheet(
            "QTableWidget { font-size: 11px; gridline-color: #ddd; }"
            "QHeaderView::section { background-color: #f5f5f5; padding: 5px; border: 1px solid #ddd; font-weight: bold; }"
        )
        self.table_positions.setColumnWidth(0, 40)
        self.table_positions.setColumnWidth(1, 110)
        self.table_positions.setColumnWidth(2, 60)
        self.table_positions.setColumnWidth(3, 90)
        self.table_positions.setColumnWidth(4, 90)
        self.table_positions.setColumnWidth(5, 90)
        self.table_positions.setColumnWidth(6, 90)
        self.table_positions.setColumnWidth(7, 60)
        self.table_positions.setColumnWidth(8, 70)
        self.table_positions.setColumnWidth(9, 70)
        root.addWidget(self.table_positions)

        return w

    def _log(self, msg: str) -> None:
        try:
            if self._parent and hasattr(self._parent, "logger") and self._parent.logger:
                self._parent.logger.log(msg)
            else:
                print(msg)
        except Exception:
            print(msg)

    def _get_trade_api(self) -> Tuple[Optional[str], Optional[str]]:
        try:
            if self._parent and hasattr(self._parent, "api_manager") and self._parent.api_manager:
                return self._parent.api_manager.next_trade_api()
        except Exception:
            return None, None
        return None, None

    def _get_book_mid(self, symbol: str) -> Optional[float]:
        sym = fix_symbol(symbol)
        if not sym:
            return None
        try:
            if self._parent and hasattr(self._parent, "ws_manager") and self._parent.ws_manager:
                p = None
                try:
                    if hasattr(self._parent.ws_manager, "get_mark_price"):
                        p = self._parent.ws_manager.get_mark_price(sym)
                except Exception:
                    p = None
                if p is None:
                    try:
                        p = self._parent.ws_manager.get_price(sym)
                    except Exception:
                        p = None
                try:
                    p0 = float(p or 0)
                except Exception:
                    p0 = 0.0
                if p0 > 0:
                    return p0
        except Exception:
            pass
        return None

    def _check_account_mode(self, api_key: str, api_secret: str, symbol: str) -> bool:
        sym = fix_symbol(symbol)
        if not sym:
            return False

        try:
            mam = signed_get("/fapi/v1/multiAssetsMargin", {}, api_key, api_secret)
            mam_on = False
            if isinstance(mam, dict):
                mam_on = str(mam.get("multiAssetsMargin")).lower() in ("true", "1")
            if not mam_on:
                self._log(f"⚠️ [{sym}] 未开启联合保证金模式，跳过下单")
                return False
        except Exception as e:
            self._log(f"⚠️ [{sym}] 检查联合保证金失败: {e}")
            return False

        try:
            pr = signed_get("/fapi/v2/positionRisk", {"symbol": sym}, api_key, api_secret)
            margin_type = ""
            if isinstance(pr, list) and pr:
                try:
                    margin_type = str((pr[0] or {}).get("marginType") or "").lower()
                except Exception:
                    margin_type = ""
            if margin_type and margin_type != "cross":
                self._log(f"⚠️ [{sym}] 不是全仓(CROSS)模式({margin_type})，跳过下单")
                return False
        except Exception as e:
            self._log(f"⚠️ [{sym}] 检查全仓模式失败: {e}")
            return False

        return True

    def _set_leverage(self, api_key: str, api_secret: str, symbol: str, leverage: int) -> bool:
        sym = fix_symbol(symbol)
        if not sym:
            return False
        try:
            r = fast_post("/fapi/v1/leverage", {"symbol": sym, "leverage": int(leverage)}, api_key, api_secret)
            if isinstance(r, dict) and isinstance(r.get("code"), int) and int(r.get("code")) < 0:
                self._log(f"⚠️ [{sym}] 设置杠杆失败: {r}")
                return False
            return True
        except Exception as e:
            self._log(f"⚠️ [{sym}] 设置杠杆异常: {e}")
            return False

    def _place_limit_order(self, symbol: str, position_side: str, margin_u: float, origin: str) -> bool:
        sym = fix_symbol(symbol)
        if not sym:
            return False

        api_key, api_secret = self._get_trade_api()
        if not api_key or not api_secret:
            self._log(f"❌ [{sym}] 无可用交易API")
            return False

        if not self._check_account_mode(api_key, api_secret, sym):
            return False

        leverage = int(self._settings.get("leverage", 50) or 50)
        if leverage < 1:
            leverage = 1

        if not self._set_leverage(api_key, api_secret, sym, leverage):
            return False

        price = self._get_book_mid(sym)
        if not price or price <= 0:
            self._log(f"❌ [{sym}] 获取价格失败（仅使用WS价格，避免REST风控）")
            return False

        try:
            margin_u = float(margin_u or 0)
        except Exception:
            margin_u = 0.0
        if margin_u <= 0:
            return False

        notional = margin_u * float(leverage)
        raw_qty = notional / float(price)

        qty = PrecisionManager.adjust_quantity(float(raw_qty), sym)
        if qty <= 0:
            self._log(f"⚠️ [{sym}] 数量过小，跳过")
            return False

        pos_u = str(position_side or "").upper().strip()
        if pos_u not in ("LONG", "SHORT"):
            pos_u = "LONG"

        bps = float(self._settings.get("limit_offset_bps", 2.0) or 0.0)
        premium = float(bps) / 10000.0

        if pos_u == "LONG":
            side = "BUY"
            limit_price = PrecisionManager.adjust_price_ceil(float(price) * (1.0 + premium), sym)
        else:
            side = "SELL"
            limit_price = PrecisionManager.adjust_price_floor(float(price) * (1.0 - premium), sym)

        qty_str = PrecisionManager.format_quantity(qty, sym)
        price_str = PrecisionManager.format_price(limit_price, sym)

        k = (sym, pos_u, origin)
        if time.time() - float(self._last_action_ts.get(k, 0.0) or 0.0) < 5.0:
            return False
        self._last_action_ts[k] = time.time()

        params = {
            "symbol": sym,
            "side": side,
            "positionSide": pos_u,
            "type": "LIMIT",
            "timeInForce": "GTC",
            "quantity": qty_str,
            "price": price_str,
        }

        r = fast_post("/fapi/v1/order", params, api_key, api_secret)
        if isinstance(r, dict) and isinstance(r.get("code"), int) and int(r.get("code")) < 0:
            self._log(f"❌ [{sym}] 下单失败: {r}")
            return False

        self._log(f"✅ [{sym}] {origin} 限价下单: {pos_u} 保证金≈{margin_u:.2f}U 杠杆={leverage}x qty={qty_str} price={price_str}")
        try:
            self._mark_symbol_order(sym, pos_u)
        except Exception:
            pass
        return True

    def _side_to_cn(self, side: str) -> str:
        s = str(side or '').upper().strip()
        return '多' if s == 'LONG' else '空'

    def _parse_side_from_item(self, it: Optional[QTableWidgetItem]) -> str:
        if it is None:
            return ''
        try:
            v = it.data(Qt.UserRole)
            if isinstance(v, str) and v.upper().strip() in ('LONG', 'SHORT'):
                return v.upper().strip()
        except Exception:
            pass
        try:
            txt = str(it.text() or '').strip()
        except Exception:
            txt = ''
        if txt in ('多', '做多'):
            return 'LONG'
        if txt in ('空', '做空'):
            return 'SHORT'
        t2 = txt.upper().strip()
        if t2 in ('LONG', 'SHORT'):
            return t2
        return ''

    def _set_symbol_row_bg(self, row: int, color: Optional[QColor]) -> None:
        if row < 0:
            return
        for c in range(self.table_symbols.columnCount()):
            it = self.table_symbols.item(row, c)
            if it is None:
                it = QTableWidgetItem("")
                self.table_symbols.setItem(row, c, it)
            try:
                if color is None:
                    it.setBackground(QColor(0, 0, 0, 0))
                else:
                    it.setBackground(color)
            except Exception:
                pass

    def _mark_symbol_order(self, symbol: str, position_side: str) -> None:
        sym = fix_symbol(symbol)
        ps = str(position_side or '').upper().strip()
        if not sym or ps not in ('LONG', 'SHORT'):
            return
        try:
            self._symbol_order_mark[sym] = (ps, float(time.time()))
        except Exception:
            self._symbol_order_mark[sym] = (ps, 0.0)

        r = self._find_symbol_row(sym)
        if r < 0:
            return
        if ps == 'LONG':
            self._set_symbol_row_bg(r, QColor('#ecfdf5'))
        else:
            self._set_symbol_row_bg(r, QColor('#fef2f2'))

    def _place_reduce_only_close(self, symbol: str, position_side: str, qty: float, origin: str) -> bool:
        sym = fix_symbol(symbol)
        if not sym:
            return False

        api_key, api_secret = self._get_trade_api()
        if not api_key or not api_secret:
            self._log(f"❌ [{sym}] 无可用交易API")
            return False

        price = self._get_book_mid(sym)
        if not price or price <= 0:
            self._log(f"❌ [{sym}] 获取价格失败")
            return False

        pos_u = str(position_side or "").upper().strip()
        if pos_u not in ("LONG", "SHORT"):
            return False

        qty_adj = PrecisionManager.adjust_quantity(float(qty or 0), sym)
        if qty_adj <= 0:
            return False

        bps = float(self._settings.get("limit_offset_bps", 2.0) or 0.0)
        premium = float(bps) / 10000.0

        if pos_u == "LONG":
            side = "SELL"
            limit_price = PrecisionManager.adjust_price_floor(float(price) * (1.0 - premium), sym)
        else:
            side = "BUY"
            limit_price = PrecisionManager.adjust_price_ceil(float(price) * (1.0 + premium), sym)

        qty_str = PrecisionManager.format_quantity(qty_adj, sym)
        price_str = PrecisionManager.format_price(limit_price, sym)

        k = (sym, pos_u, origin)
        if time.time() - float(self._last_action_ts.get(k, 0.0) or 0.0) < 5.0:
            return False
        self._last_action_ts[k] = time.time()

        params = {
            "symbol": sym,
            "side": side,
            "positionSide": pos_u,
            "type": "LIMIT",
            "timeInForce": "GTC",
            "quantity": qty_str,
            "price": price_str,
            "reduceOnly": "true",
        }

        r = fast_post("/fapi/v1/order", params, api_key, api_secret)
        if isinstance(r, dict) and isinstance(r.get("code"), int) and int(r.get("code")) < 0:
            self._log(f"❌ [{sym}] 平仓失败: {r}")
            return False

        self._log(f"✅ [{sym}] {origin} 限价平仓: {pos_u} qty={qty_str} price={price_str}")
        return True

    def _left_select_all(self) -> None:
        for r in range(self.table_symbols.rowCount()):
            it = self.table_symbols.item(r, 0)
            if it is not None:
                it.setCheckState(Qt.Checked)

    def _left_select_none(self) -> None:
        for r in range(self.table_symbols.rowCount()):
            it = self.table_symbols.item(r, 0)
            if it is not None:
                it.setCheckState(Qt.Unchecked)

    def _left_get_checked_symbols(self) -> List[str]:
        out: List[str] = []
        for r in range(self.table_symbols.rowCount()):
            it = self.table_symbols.item(r, 0)
            if it is None or it.checkState() != Qt.Checked:
                continue
            sym_it = self.table_symbols.item(r, 1)
            sym = fix_symbol(str(sym_it.text() if sym_it else '').strip())
            if sym:
                out.append(sym)
        return out

    def _left_delete_checked(self) -> None:
        removed = 0
        r = self.table_symbols.rowCount() - 1
        while r >= 0:
            it = self.table_symbols.item(r, 0)
            if it is not None and it.checkState() == Qt.Checked:
                sym_it = self.table_symbols.item(r, 1)
                sym = fix_symbol(str(sym_it.text() if sym_it else '').strip())
                try:
                    if sym and self._parent and hasattr(self._parent, 'db_manager') and self._parent.db_manager:
                        self._parent.db_manager.remove_oneu_rebalance_symbol(sym)
                except Exception:
                    pass
                self.table_symbols.removeRow(r)
                removed += 1
            r -= 1
        if removed > 0:
            self._save_settings()
            self._update_left_status()

    def _left_add_from_clipboard(self) -> None:
        text = ""
        try:
            text = QApplication.clipboard().text() or ""
        except Exception:
            text = ""
        text = (text or "").strip()
        if not text:
            QMessageBox.information(self, "提示", "剪贴板为空")
            return

        parts = re.split(r"[,，;\s]+", text.upper())
        symbols = [fix_symbol(p) for p in parts if p and fix_symbol(p)]
        if not symbols:
            QMessageBox.information(self, "提示", "未识别到币种")
            return

        existing = set()
        for r in range(self.table_symbols.rowCount()):
            it = self.table_symbols.item(r, 1)
            if it is not None:
                existing.add(str(it.text() or "").strip().upper())

        added = 0
        for s in symbols:
            if s in existing:
                continue
            try:
                if self._parent and hasattr(self._parent, 'db_manager') and self._parent.db_manager:
                    self._parent.db_manager.add_oneu_rebalance_symbol(s)
            except Exception:
                pass
            self._add_symbol_row(s)
            existing.add(s)
            added += 1

        if added > 0:
            self._save_settings()
            self._log(f"✅ 已添加 {added} 个币种")
            self._update_left_status()

    def _left_manual_limit_order(self) -> None:
        symbols = self._left_get_checked_symbols()
        if not symbols:
            QMessageBox.information(self, "提示", "请先勾选币种")
            return

        amount = float(self._settings.get("auto_order_amount", 1.0) or 1.0)
        dlg = QDialog(self)
        dlg.setWindowTitle("限价下单")
        lay = QVBoxLayout(dlg)
        row = QHBoxLayout()
        row.addWidget(QLabel("保证金金额"))
        spin = QDoubleSpinBox()
        spin.setRange(0.1, 1000.0)
        spin.setDecimals(2)
        spin.setValue(amount)
        spin.setSuffix(" U")
        spin.setFixedWidth(140)
        row.addWidget(spin)
        row.addStretch()
        lay.addLayout(row)

        btns = QHBoxLayout()
        btns.addStretch()
        ok = QPushButton("确认")
        cancel = QPushButton("取消")
        ok.clicked.connect(dlg.accept)
        cancel.clicked.connect(dlg.reject)
        btns.addWidget(ok)
        btns.addWidget(cancel)
        lay.addLayout(btns)

        if dlg.exec_() != QDialog.Accepted:
            return

        margin_u = float(spin.value())

        pos_side = None
        try:
            want_long = bool(self.chk_allow_long.isChecked())
            want_short = bool(self.chk_allow_short.isChecked())
        except Exception:
            want_long = True
            want_short = True

        if want_long and not want_short:
            pos_side = "LONG"
        elif want_short and not want_long:
            pos_side = "SHORT"
        else:
            QMessageBox.information(self, "提示", "手工下单请只勾选一个方向（多/空）")
            return

        ok_n = 0
        for s in symbols:
            if self._place_limit_order(s, pos_side, margin_u, "手工下单"):
                ok_n += 1
        self._log(f"📌 手工下单完成: 成功 {ok_n}/{len(symbols)}")

    def _toggle_auto_order(self, enabled: bool) -> None:
        self._log(f"📌 自动下单: {'开启' if enabled else '关闭'}")
        if enabled:
            try:
                self._start_divergence_scan(reason='auto_order')
            except Exception:
                pass
            try:
                self._auto_order_tick()
            except Exception:
                pass

    def _on_div_tf_changed(self, _value: str) -> None:
        self._save_settings()
        try:
            try:
                tf = str(self.combo_div_tf.currentText() or '')
            except Exception:
                tf = ''
            if tf:
                self._log(f"📌 1U 背离周期已切换: {tf}")
            self._start_divergence_scan(reason='tf_changed')
        except Exception:
            pass

    def _on_order_dir_changed(self, _v: int) -> None:
        self._save_settings()

    def _ensure_divergence_analyzer(self):
        if self._divergence_analyzer is not None:
            return self._divergence_analyzer
        try:
            if self._parent and hasattr(self._parent, '_divergence_analyzer'):
                an = getattr(self._parent, '_divergence_analyzer', None)
                if an is not None:
                    self._divergence_analyzer = an
                    return self._divergence_analyzer
        except Exception:
            pass

        try:
            from analysis.divergence_analyzer import DivergenceAnalyzer

            ka = None
            try:
                if self._parent and hasattr(self._parent, 'kline_analyzer'):
                    ka = getattr(self._parent, 'kline_analyzer', None)
            except Exception:
                ka = None
            if ka is not None:
                self._divergence_analyzer = DivergenceAnalyzer(ka)
        except Exception:
            self._divergence_analyzer = None
        return self._divergence_analyzer

    def _get_divergence_detector(self):
        try:
            if self._parent and hasattr(self._parent, '_divergence_detector'):
                return getattr(self._parent, '_divergence_detector', None)
        except Exception:
            return None
        return None

    def _timeframe_seconds(self, tf: str) -> int:
        tf_u = str(tf or '').strip()
        m = {
            '5m': 300,
            '15m': 900,
            '30m': 1800,
            '1h': 3600,
            '4h': 14400,
            '1d': 86400,
            '1w': 604800,
        }
        return int(m.get(tf_u, 3600))

    def _cleanup_div_signal_history(self) -> None:
        try:
            now = time.time()
            ttl = float(self._div_signal_history_ttl_sec or 0)
            if ttl <= 0:
                ttl = 3600.0
            expired = [k for k, ts in (self._div_signal_history or {}).items() if now - float(ts or 0) > ttl]
            for k in expired:
                self._div_signal_history.pop(k, None)
        except Exception:
            return

    def _pick_latest_div(self, divs: list) -> Optional[Dict]:
        if not isinstance(divs, list) or not divs:
            return None
        best = None
        best_t = 0
        for d in divs:
            if not isinstance(d, dict):
                continue
            try:
                t = int(d.get('time', 0) or 0)
            except Exception:
                t = 0
            if t > best_t:
                best_t = t
                best = d
        return best

    def _auto_order_tick(self) -> None:
        try:
            if not bool(self.btn_left_auto_order.isChecked()):
                return
        except Exception:
            return

        try:
            self._start_divergence_scan(reason='auto_order_tick')
        except Exception:
            pass

        tf = None
        try:
            tf = self.combo_div_tf.currentText()
        except Exception:
            tf = None
        tf = str(tf or self._settings.get('divergence_timeframe', '4h') or '4h')

        allow_long = True
        allow_short = True
        try:
            allow_long = bool(self.chk_allow_long.isChecked())
            allow_short = bool(self.chk_allow_short.isChecked())
        except Exception:
            allow_long = bool(self._settings.get('allow_long', True))
            allow_short = bool(self._settings.get('allow_short', True))
        if not allow_long and not allow_short:
            return

        try:
            now_ts = float(time.time())
        except Exception:
            now_ts = 0.0
        try:
            tf_sec0 = float(self._timeframe_seconds(tf) or 3600)
        except Exception:
            tf_sec0 = 3600.0
        scan_interval = max(10.0, min(120.0, tf_sec0 / 6.0))
        try:
            last_scan = float(self._last_auto_order_scan_ts or 0.0)
        except Exception:
            last_scan = 0.0
        if now_ts > 0 and last_scan > 0 and (now_ts - last_scan) < scan_interval:
            return
        self._last_auto_order_scan_ts = now_ts if now_ts > 0 else time.time()

        self._cleanup_div_signal_history()
        now = int(time.time())
        tf_sec = self._timeframe_seconds(tf)
        max_age = int(tf_sec * 3)

        symbols_checked = self._left_get_checked_symbols()
        if symbols_checked:
            symbols = symbols_checked
        else:
            symbols = self._get_all_symbols_from_table()

        if not symbols:
            return

        try:
            order_u = float(self._settings.get('auto_order_amount', 1.0) or 1.0)
        except Exception:
            order_u = 1.0
        if order_u <= 0:
            return

        ok_n = 0
        for sym0 in symbols:
            sym = fix_symbol(sym0)
            if not sym:
                continue

            try:
                if sym in self._auto_order_disabled:
                    continue
            except Exception:
                pass

            with self._symbol_signal_lock:
                latest = dict(self._symbol_signal_cache.get(sym) or {})

            bullish = latest.get('bullish') if isinstance(latest, dict) else None
            bearish = latest.get('bearish') if isinstance(latest, dict) else None

            cand = None
            cand_type = None
            cand_t = 0

            candidates = []
            if allow_long and isinstance(bullish, dict):
                try:
                    candidates.append(('bullish', bullish, int(bullish.get('time', 0) or 0)))
                except Exception:
                    pass
            if allow_short and isinstance(bearish, dict):
                try:
                    candidates.append(('bearish', bearish, int(bearish.get('time', 0) or 0)))
                except Exception:
                    pass

            for ttp, dd, tt in candidates:
                if int(tt or 0) > int(cand_t or 0):
                    cand_type = ttp
                    cand = dd
                    cand_t = int(tt or 0)

            if cand is None or not cand_type or cand_t <= 0:
                continue

            if now - int(cand_t) > max_age:
                continue

            key = (sym, tf, cand_type, int(cand_t))
            if key in self._div_signal_history:
                continue

            if cand_type == 'bullish':
                pos_side = 'LONG'
                origin = f"自动下单 {tf} 底背离"
            else:
                pos_side = 'SHORT'
                origin = f"自动下单 {tf} 顶背离"

            if pos_side == 'LONG' and not allow_long:
                continue
            if pos_side == 'SHORT' and not allow_short:
                continue

            try:
                if float(self._last_positions_map.get((sym, pos_side), 0.0) or 0.0) > 1e-12:
                    continue
            except Exception:
                pass

            if self._place_limit_order(sym, pos_side, float(order_u), origin):
                ok_n += 1
                self._div_signal_history[key] = time.time()
                try:
                    self._last_positions_map[(sym, pos_side)] = 1.0
                except Exception:
                    pass

        if ok_n > 0:
            self._log(f"📌 自动下单触发: 成功 {ok_n}/{len(symbols)} (周期={tf})")

    def _right_select_all(self) -> None:
        for r in range(self.table_positions.rowCount()):
            it = self.table_positions.item(r, 0)
            if it is not None:
                it.setCheckState(Qt.Checked)

    def _right_select_none(self) -> None:
        for r in range(self.table_positions.rowCount()):
            it = self.table_positions.item(r, 0)
            if it is not None:
                it.setCheckState(Qt.Unchecked)

    def _get_checked_positions(self) -> List[Tuple[str, str, float, float]]:
        out: List[Tuple[str, str, float, float]] = []
        for r in range(self.table_positions.rowCount()):
            it = self.table_positions.item(r, 0)
            if it is None or it.checkState() != Qt.Checked:
                continue
            sym_it = self.table_positions.item(r, 1)
            side_it = self.table_positions.item(r, 2)
            qty_it = self.table_positions.item(r, 3)
            pnl_it = self.table_positions.item(r, 6)
            sym = str(sym_it.text() if sym_it else "").strip()
            side = self._parse_side_from_item(side_it)
            qty = safe_float(qty_it.text() if qty_it else 0, 0.0)
            pnl = safe_float(pnl_it.text() if pnl_it else 0, 0.0)
            if side in ("LONG", "SHORT") and sym:
                out.append((sym, side, float(qty), float(pnl)))
        return out

    def _right_manual_add(self) -> None:
        rows = self._get_checked_positions()
        if not rows:
            QMessageBox.information(self, "提示", "请先勾选持仓")
            return

        dlg = QDialog(self)
        dlg.setWindowTitle("手工补仓")
        lay = QVBoxLayout(dlg)
        row = QHBoxLayout()
        row.addWidget(QLabel("保证金金额"))
        spin = QDoubleSpinBox()
        spin.setRange(0.1, 1000.0)
        spin.setDecimals(2)
        spin.setValue(1.0)
        spin.setSuffix(" U")
        spin.setFixedWidth(140)
        row.addWidget(spin)
        row.addStretch()
        lay.addLayout(row)

        btns = QHBoxLayout()
        btns.addStretch()
        ok = QPushButton("确认")
        cancel = QPushButton("取消")
        ok.clicked.connect(dlg.accept)
        cancel.clicked.connect(dlg.reject)
        btns.addWidget(ok)
        btns.addWidget(cancel)
        lay.addLayout(btns)

        if dlg.exec_() != QDialog.Accepted:
            return

        margin_u = float(spin.value())
        ok_n = 0
        for sym, pos_side, _qty, _pnl in rows:
            if self._place_limit_order(sym, pos_side, margin_u, "手工补仓"):
                ok_n += 1
        self._log(f"📌 手工补仓完成: 成功 {ok_n}/{len(rows)}")

    def _toggle_auto_add(self, enabled: bool) -> None:
        self._log(f"📌 自动补仓: {'开启' if enabled else '关闭'}")

    def _right_manual_close(self) -> None:
        rows = self._get_checked_positions()
        if not rows:
            QMessageBox.information(self, "提示", "请先勾选持仓")
            return

        dlg = QDialog(self)
        dlg.setWindowTitle("手工平仓")
        lay = QVBoxLayout(dlg)

        msg = QLabel(f"即将平仓 {len(rows)} 个持仓，是否继续？")
        msg.setWordWrap(True)
        lay.addWidget(msg)

        chk_continue = QCheckBox("平仓后继续对该币自动下单")
        try:
            chk_continue.setChecked(bool(self._settings.get('continue_after_auto_close', True)))
        except Exception:
            chk_continue.setChecked(True)
        lay.addWidget(chk_continue)

        btns = QHBoxLayout()
        btns.addStretch()
        ok = QPushButton("确认")
        cancel = QPushButton("取消")
        ok.clicked.connect(dlg.accept)
        cancel.clicked.connect(dlg.reject)
        btns.addWidget(ok)
        btns.addWidget(cancel)
        lay.addLayout(btns)

        if dlg.exec_() != QDialog.Accepted:
            return

        continue_flag = bool(chk_continue.isChecked())

        ok_n = 0
        touched = set()
        for sym, pos_side, qty, _pnl in rows:
            if self._place_reduce_only_close(sym, pos_side, qty, "手工平仓"):
                ok_n += 1
                touched.add(str(sym).upper().strip())

        self._apply_symbol_continue_flags(touched, continue_flag)
        self._log(f"📌 手工平仓完成: 成功 {ok_n}/{len(rows)}")

    def _toggle_auto_close(self, enabled: bool) -> None:
        self._log(f"📌 自动平仓: {'开启' if enabled else '关闭'}")

    def _refresh_positions(self) -> None:
        self._update_left_status()
        try:
            self._refresh_symbol_table_market()
        except Exception:
            pass
        try:
            self._refresh_symbol_table_signals()
        except Exception:
            pass

        pm = None
        try:
            if self._parent and hasattr(self._parent, "position_manager"):
                pm = self._parent.position_manager
        except Exception:
            pm = None

        positions_by_symbol = {}
        try:
            if pm is not None and hasattr(pm, "get_positions"):
                positions_by_symbol = pm.get_positions() or {}
        except Exception:
            positions_by_symbol = {}

        rows: List[Dict] = []
        try:
            for sym, sides in (positions_by_symbol or {}).items():
                if not isinstance(sides, dict):
                    continue
                for ps_key in ("long", "short"):
                    pd = sides.get(ps_key)
                    if not isinstance(pd, dict):
                        continue
                    pos_side = str(pd.get("position_side") or pd.get("positionSide") or "").upper().strip()
                    if pos_side not in ("LONG", "SHORT"):
                        pos_side = "LONG" if ps_key == "long" else "SHORT"
                    rows.append(
                        {
                            "symbol": str(pd.get("symbol") or sym or "").upper().strip(),
                            "position_side": pos_side,
                            "amount": safe_float(pd.get("amount", 0), 0.0),
                            "entry_price": safe_float(pd.get("entry_price", 0), 0.0),
                            "mark_price": safe_float(pd.get("mark_price", 0), 0.0),
                            "pnl": safe_float(pd.get("pnl", 0), 0.0),
                            "leverage": int(safe_float(pd.get("leverage", 1), 1)),
                            "margin_type": str(pd.get("margin_type", "") or "").upper(),
                            "margin_u": safe_float(pd.get("margin_u", 0), 0.0),
                        }
                    )
        except Exception:
            rows = []

        self.table_positions.setRowCount(len(rows))

        total_pnl = 0.0
        pos_mark_map: Dict[str, set] = {}
        for r, item in enumerate(rows):
            sym = item["symbol"]
            pos_side = item["position_side"]
            pnl = float(item["pnl"] or 0.0)
            total_pnl += pnl

            try:
                if sym:
                    if sym not in pos_mark_map:
                        pos_mark_map[sym] = set()
                    pos_mark_map[sym].add(str(pos_side).upper().strip())
            except Exception:
                pass

            chk = QTableWidgetItem("")
            chk.setFlags(chk.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            chk.setCheckState(Qt.Unchecked)
            self.table_positions.setItem(r, 0, chk)

            self.table_positions.setItem(r, 1, QTableWidgetItem(sym))

            side_item = QTableWidgetItem(self._side_to_cn(pos_side))
            try:
                side_item.setData(Qt.UserRole, str(pos_side).upper().strip())
            except Exception:
                pass
            if pos_side == "LONG":
                side_item.setForeground(QColor("#059669"))
            else:
                side_item.setForeground(QColor("#dc2626"))
            f = QFont()
            f.setBold(True)
            side_item.setFont(f)
            self.table_positions.setItem(r, 2, side_item)

            self.table_positions.setItem(r, 3, QTableWidgetItem(f"{float(item['amount']):.6f}"))
            self.table_positions.setItem(r, 4, QTableWidgetItem(f"{float(item['entry_price']):.6f}"))
            self.table_positions.setItem(r, 5, QTableWidgetItem(f"{float(item['mark_price']):.6f}"))

            pnl_item = QTableWidgetItem(f"{pnl:+.2f}")
            if pnl > 0:
                pnl_item.setForeground(QColor("#059669"))
            elif pnl < 0:
                pnl_item.setForeground(QColor("#dc2626"))
            self.table_positions.setItem(r, 6, pnl_item)

            self.table_positions.setItem(r, 7, QTableWidgetItem(str(item["leverage"])))
            mu = float(item.get('margin_u') or 0.0)
            mu_item = QTableWidgetItem(f"{mu:.2f}")
            try:
                mt = str(item.get('margin_type') or '').upper().strip()
                if mt:
                    mu_item.setToolTip(mt)
            except Exception:
                pass
            self.table_positions.setItem(r, 8, mu_item)

            try:
                tf0 = str(self.combo_div_tf.currentText() or '4h')
            except Exception:
                tf0 = '4h'
            sig_txt = '-'
            try:
                with self._symbol_signal_lock:
                    sig_txt = str((self._symbol_signal_cache.get(sym) or {}).get('signal') or '-')
            except Exception:
                sig_txt = '-'
            if not sig_txt or sig_txt == '-':
                sig_txt = '-'
            elif not str(sig_txt).startswith(str(tf0)):
                # 不同周期的旧信号：仍展示，但避免误解
                sig_txt = str(sig_txt)
            sig_item = QTableWidgetItem(str(sig_txt))
            try:
                if str(sig_txt).endswith('多'):
                    sig_item.setForeground(QColor('#059669'))
                elif str(sig_txt).endswith('空'):
                    sig_item.setForeground(QColor('#dc2626'))
            except Exception:
                pass
            self.table_positions.setItem(r, 9, sig_item)

        self.lbl_position_count.setText(f"持仓: {len(rows)}")
        self.lbl_total_pnl.setText(f"总盈亏: {total_pnl:+.2f} U")
        if total_pnl > 0:
            self.lbl_total_pnl.setStyleSheet("font-weight: bold; color: #059669;")
        elif total_pnl < 0:
            self.lbl_total_pnl.setStyleSheet("font-weight: bold; color: #dc2626;")
        else:
            self.lbl_total_pnl.setStyleSheet("font-weight: bold; color: #6b7280;")

        try:
            if bool(self.btn_right_auto_add.isChecked()):
                self._auto_add_tick(rows)
        except Exception:
            pass

        try:
            if bool(self.btn_right_auto_close.isChecked()):
                self._auto_close_tick(rows)
        except Exception:
            pass

        try:
            pm2 = {}
            for it in rows:
                sym = str(it.get('symbol') or '').upper().strip()
                ps = str(it.get('position_side') or '').upper().strip()
                amt = float(it.get('amount') or 0.0)
                if sym and ps in ('LONG', 'SHORT') and abs(amt) > 1e-12:
                    pm2[(sym, ps)] = abs(float(amt))
            self._last_positions_map = pm2
        except Exception:
            self._last_positions_map = {}

        try:
            now_ts = float(time.time())
        except Exception:
            now_ts = 0.0
        try:
            for rr in range(self.table_symbols.rowCount()):
                it_sym = self.table_symbols.item(rr, 1)
                sym = fix_symbol(str(it_sym.text() if it_sym else '').strip())
                if not sym:
                    continue

                ss = pos_mark_map.get(sym) if isinstance(pos_mark_map, dict) else None
                if ss and isinstance(ss, set) and ss:
                    if 'LONG' in ss and 'SHORT' in ss:
                        self._set_symbol_row_bg(rr, QColor('#f5f3ff'))
                    elif 'LONG' in ss:
                        self._set_symbol_row_bg(rr, QColor('#ecfdf5'))
                    else:
                        self._set_symbol_row_bg(rr, QColor('#fef2f2'))
                    continue

                # 无持仓但刚下过单：短时间保留标色
                mk = None
                try:
                    mk = self._symbol_order_mark.get(sym)
                except Exception:
                    mk = None
                if isinstance(mk, tuple) and len(mk) >= 2:
                    ps, ts0 = mk[0], float(mk[1] or 0.0)
                    if now_ts > 0 and ts0 > 0 and (now_ts - ts0) <= 25.0:
                        if str(ps).upper().strip() == 'LONG':
                            self._set_symbol_row_bg(rr, QColor('#ecfdf5'))
                        else:
                            self._set_symbol_row_bg(rr, QColor('#fef2f2'))
                        continue

                self._set_symbol_row_bg(rr, None)
        except Exception:
            pass

        try:
            if bool(self.btn_left_auto_order.isChecked()):
                self._auto_order_tick()
        except Exception:
            pass

    def _auto_add_tick(self, rows: List[Dict]) -> None:
        margin_u = 1.0
        try:
            step_u = float(self._settings.get('auto_add_step_u', 20.0) or 20.0)
        except Exception:
            step_u = 20.0
        if step_u <= 0:
            step_u = 20.0
        for it in rows:
            sym = it.get("symbol")
            pos_side = it.get("position_side")
            pnl = float(it.get("pnl") or 0.0)
            k = (str(sym or ""), str(pos_side or ""))
            already = int(self._auto_add_state.get(k, 0) or 0)

            target = -float(step_u) * float(already + 1)
            if pnl <= target - 1e-9:
                if self._place_limit_order(str(sym), str(pos_side), margin_u, "自动补仓"):
                    self._auto_add_state[k] = already + 1

    def _auto_close_tick(self, rows: List[Dict]) -> None:
        try:
            thr = float(self._settings.get("auto_close_profit", 2.0) or 2.0)
        except Exception:
            thr = 2.0

        closed_syms = set()
        for it in rows:
            sym = it.get("symbol")
            pos_side = it.get("position_side")
            pnl = float(it.get("pnl") or 0.0)
            qty = float(it.get("amount") or 0.0)
            if pnl >= thr and qty > 0:
                if self._place_reduce_only_close(str(sym), str(pos_side), float(qty), "自动平仓"):
                    closed_syms.add(str(sym).upper().strip())

        try:
            if closed_syms:
                continue_flag = bool(self._settings.get('continue_after_auto_close', True))
                self._apply_symbol_continue_flags(closed_syms, continue_flag)
        except Exception:
            pass

    def _apply_symbol_continue_flags(self, symbols: set, continue_flag: bool) -> None:
        try:
            syms = set([str(s).upper().strip() for s in (symbols or set()) if s])
        except Exception:
            syms = set()
        if not syms:
            return

        changed = False
        if continue_flag:
            for s in syms:
                if s in self._auto_order_disabled:
                    self._auto_order_disabled.discard(s)
                    changed = True
        else:
            for s in syms:
                if s and s not in self._auto_order_disabled:
                    self._auto_order_disabled.add(s)
                    changed = True

        if changed:
            self._save_settings()

    def _update_left_status(self) -> None:
        n = self.table_symbols.rowCount()
        self.lbl_left_status.setText(f"币种: {n}")
        self.lbl_left_hint.setText(
            "下单前会检查：全仓(CROSS) + 联合保证金(multiAssetsMargin)。不满足则跳过，不会自动修改。"
        )

    def _open_settings(self) -> None:
        dlg = _OneUSettingsDialog(self._settings, self)
        if dlg.exec_() != QDialog.Accepted:
            return
        self._settings = dlg.get_settings()
        self._save_settings()

    def _load_settings(self) -> None:
        try:
            if self._parent and hasattr(self._parent, "db_manager") and self._parent.db_manager:
                raw = self._parent.db_manager.load_strategy_config("oneu_leverage_rebalance")
                if isinstance(raw, str) and raw:
                    import json

                    obj = json.loads(raw)
                    if isinstance(obj, dict):
                        self._settings.update(obj)
        except Exception:
            pass

        try:
            dis = self._settings.get('auto_order_disabled_symbols', [])
            if isinstance(dis, list):
                self._auto_order_disabled = set([str(s).upper().strip() for s in dis if s])
            else:
                self._auto_order_disabled = set()
        except Exception:
            self._auto_order_disabled = set()

        try:
            allow_long = bool(self._settings.get('allow_long', True))
            allow_short = bool(self._settings.get('allow_short', True))
            if hasattr(self, 'chk_allow_long') and self.chk_allow_long is not None:
                self.chk_allow_long.setChecked(bool(allow_long))
            if hasattr(self, 'chk_allow_short') and self.chk_allow_short is not None:
                self.chk_allow_short.setChecked(bool(allow_short))
        except Exception:
            pass

        try:
            tf = str(self._settings.get('divergence_timeframe', '4h') or '4h')
            if hasattr(self, 'combo_div_tf') and self.combo_div_tf is not None:
                if self.combo_div_tf.findText(tf) >= 0:
                    self.combo_div_tf.setCurrentText(tf)
        except Exception:
            pass

        self._update_left_status()

    def _load_symbols(self) -> None:
        symbols: List[str] = []
        try:
            if self._parent and hasattr(self._parent, 'db_manager') and self._parent.db_manager:
                symbols = self._parent.db_manager.get_oneu_rebalance_symbols() or []
        except Exception:
            symbols = []

        if not symbols:
            try:
                symbols = [fix_symbol(s) for s in (self._settings.get('symbols') or []) if fix_symbol(s)]
            except Exception:
                symbols = []

            if symbols:
                try:
                    if self._parent and hasattr(self._parent, 'db_manager') and self._parent.db_manager:
                        for s in symbols:
                            self._parent.db_manager.add_oneu_rebalance_symbol(s)
                except Exception:
                    pass

        for s in symbols:
            self._add_symbol_row(s)
        self._update_left_status()

    def _get_all_symbols_from_table(self) -> List[str]:
        out: List[str] = []
        for r in range(self.table_symbols.rowCount()):
            it = self.table_symbols.item(r, 1)
            sym = fix_symbol(str(it.text() if it else '').strip())
            if sym:
                out.append(sym)
        return out

    def _find_symbol_row(self, symbol: str) -> int:
        sym_u = fix_symbol(symbol)
        if not sym_u:
            return -1
        for r in range(self.table_symbols.rowCount()):
            it = self.table_symbols.item(r, 1)
            if it is not None and str(it.text() or '').upper().strip() == sym_u:
                return r
        return -1

    def _add_symbol_row(self, symbol: str) -> None:
        sym = fix_symbol(symbol)
        if not sym:
            return
        if self._find_symbol_row(sym) >= 0:
            return
        r = self.table_symbols.rowCount()
        self.table_symbols.insertRow(r)

        chk = QTableWidgetItem("")
        chk.setFlags(chk.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
        chk.setCheckState(Qt.Unchecked)
        self.table_symbols.setItem(r, 0, chk)
        self.table_symbols.setItem(r, 1, QTableWidgetItem(sym))

        self.table_symbols.setItem(r, 2, QTableWidgetItem("-"))
        self.table_symbols.setItem(r, 3, QTableWidgetItem("-"))
        self.table_symbols.setItem(r, 4, QTableWidgetItem("-"))
        self.table_symbols.setItem(r, 5, QTableWidgetItem("-"))

    def _refresh_symbol_table_market(self) -> None:
        try:
            now_ts = float(time.time())
        except Exception:
            now_ts = 0.0
        if now_ts > 0 and (now_ts - float(self._last_market_fetch_ts or 0.0)) < 6.0:
            return
        self._last_market_fetch_ts = now_ts if now_ts > 0 else time.time()

        syms = self._get_all_symbols_from_table()
        if not syms:
            return

        for sym in syms:
            info = {}
            px = None
            try:
                if self._parent and hasattr(self._parent, 'ws_manager') and self._parent.ws_manager:
                    p = None
                    try:
                        if hasattr(self._parent.ws_manager, 'get_mark_price'):
                            p = self._parent.ws_manager.get_mark_price(sym)
                    except Exception:
                        p = None
                    if p is None:
                        try:
                            p = self._parent.ws_manager.get_price(sym)
                        except Exception:
                            p = None
                    px = float(p or 0)
                    if px and px > 0:
                        info['price'] = float(px)
            except Exception:
                pass

            if info:
                self._market_cache[sym] = info

        for sym in syms:
            r = self._find_symbol_row(sym)
            if r < 0:
                continue
            info = self._market_cache.get(sym) or {}
            p = info.get('price')
            chg = info.get('priceChangePercent')
            vol = info.get('quoteVolume')

            if p is not None:
                self.table_symbols.setItem(r, 2, QTableWidgetItem(f"{float(p):.6f}"))
            # 为避免风控：不在UI刷新里走REST拉24hr
            if chg is None:
                self.table_symbols.setItem(r, 3, QTableWidgetItem("-"))
            if vol is None:
                self.table_symbols.setItem(r, 4, QTableWidgetItem("-"))

    def _refresh_symbol_table_signals(self) -> None:
        syms = self._get_all_symbols_from_table()
        if not syms:
            return
        for sym in syms:
            r = self._find_symbol_row(sym)
            if r < 0:
                continue
            with self._symbol_signal_lock:
                sig = (self._symbol_signal_cache.get(sym) or {}).get('signal') or '-'
            it = QTableWidgetItem(str(sig))
            try:
                if str(sig).endswith('多'):
                    it.setForeground(QColor('#059669'))
                elif str(sig).endswith('空'):
                    it.setForeground(QColor('#dc2626'))
            except Exception:
                pass
            self.table_symbols.setItem(r, 5, it)

    def _normalize_symbol(self, symbol: str) -> str:
        try:
            sym = str(symbol or '').upper().strip()
        except Exception:
            sym = str(symbol or '')
        try:
            if sym and (not sym.endswith('USDT')):
                sym = sym + 'USDT'
        except Exception:
            pass
        return sym

    def _invalidate_kline_cache(self, symbol: str, timeframe: str) -> None:
        try:
            if not self._parent or not hasattr(self._parent, 'kline_analyzer'):
                return
            ka = getattr(self._parent, 'kline_analyzer', None)
            if ka is None:
                return
            sym_u = self._normalize_symbol(symbol)
            tf_u = str(timeframe or '').strip()
            if not sym_u or not tf_u:
                return

            cache_key = f"{sym_u}_{tf_u}"
            legacy_key = f"{str(symbol or '').upper().strip()}_{tf_u}"

            for k in (cache_key, legacy_key):
                try:
                    if hasattr(ka, '_cache') and isinstance(getattr(ka, '_cache', None), dict):
                        ka._cache.pop(k, None)
                except Exception:
                    pass
                try:
                    if hasattr(ka, '_cache_time') and isinstance(getattr(ka, '_cache_time', None), dict):
                        ka._cache_time.pop(k, None)
                except Exception:
                    pass
        except Exception:
            return

    def _start_divergence_scan(self, *, reason: str = '') -> None:
        with self._div_scan_lock:
            self._div_scan_enabled = True
            if self._div_scan_thread is not None and self._div_scan_thread.is_alive():
                try:
                    self._log(f"ℹ️ 1U 背离扫描已在运行 (reason={reason})")
                except Exception:
                    pass
                return
            self._div_scan_stop_flag = False
            self._div_scan_thread = threading.Thread(
                target=self._divergence_scan_loop,
                daemon=True,
                name='OneU_DivergenceScan',
            )
            self._div_scan_thread.start()
            try:
                self._log(f"✅ 1U 背离扫描线程已启动 (reason={reason})")
            except Exception:
                pass

    def _divergence_scan_loop(self) -> None:
        while True:
            try:
                if bool(self._div_scan_stop_flag):
                    return
                if not bool(self._div_scan_enabled):
                    time.sleep(0.5)
                    continue

                try:
                    tf = str(self.combo_div_tf.currentText() or '4h')
                except Exception:
                    tf = '4h'

                syms = self._get_all_symbols_from_table()
                if not syms:
                    time.sleep(1.0)
                    continue

                sym = None
                force_refresh = False
                with self._div_scan_lock:
                    if self._div_force_refresh_queue:
                        sym = self._div_force_refresh_queue.pop(0)
                        force_refresh = True

                if not sym:
                    try:
                        idx = int(getattr(self, '_signal_scan_idx', 0) or 0)
                    except Exception:
                        idx = 0
                    if idx < 0:
                        idx = 0
                    sym = syms[idx % len(syms)]
                    self._signal_scan_idx = idx + 1

                sym = fix_symbol(sym)
                if sym:
                    try:
                        self._compute_and_cache_divergence(sym, tf, force_refresh=force_refresh)
                        try:
                            QTimer.singleShot(0, self._refresh_symbol_table_signals)
                        except Exception:
                            pass
                        try:
                            now0 = float(time.time())
                        except Exception:
                            now0 = 0.0
                        try:
                            last0 = float(self._div_last_log_ts or 0.0)
                        except Exception:
                            last0 = 0.0
                        if force_refresh or (now0 > 0 and (now0 - last0) >= 10.0):
                            try:
                                self._div_last_log_ts = now0 if now0 > 0 else time.time()
                            except Exception:
                                pass
                            try:
                                self._log(f"🔎 1U 背离刷新: {sym} {tf}{' (force)' if force_refresh else ''}")
                            except Exception:
                                pass
                    except Exception as e:
                        try:
                            self._log(f"⚠️ 1U 背离扫描异常: {e}")
                        except Exception:
                            pass

            except Exception:
                pass

            time.sleep(5.0)

    def _compute_and_cache_divergence(self, symbol: str, timeframe: str, *, force_refresh: bool = False) -> None:
        sym = fix_symbol(symbol)
        tf = str(timeframe or '').strip()
        if not sym or not tf:
            return

        an = self._ensure_divergence_analyzer()
        if an is None or not hasattr(an, 'detect_divergence'):
            return

        try:
            limit = int(self._settings.get('divergence_kline_limit', 260) or 260)
        except Exception:
            limit = 260
        if limit < 50:
            limit = 50

        if force_refresh:
            self._invalidate_kline_cache(sym, tf)

        dd = None
        try:
            dd = an.detect_divergence(sym, tf, limit=limit) or {}
        except Exception as e:
            try:
                self._log(f"⚠️ 1U 背离计算失败: {sym} {tf} {e}")
            except Exception:
                pass
            dd = {}

        bullish_div = None
        bearish_div = None
        try:
            bullish_div = self._pick_latest_div((dd or {}).get('bullish', []) or [])
            bearish_div = self._pick_latest_div((dd or {}).get('bearish', []) or [])
        except Exception:
            bullish_div = None
            bearish_div = None

        bullish_sig = None
        bearish_sig = None
        t_bull = 0
        t_bear = 0

        if isinstance(bullish_div, dict):
            try:
                t_bull = int(bullish_div.get('time', 0) or 0)
            except Exception:
                t_bull = 0
            if t_bull > 0:
                bullish_sig = {
                    'time': t_bull,
                    'price': bullish_div.get('price', 0),
                    'strength': bullish_div.get('strength', ''),
                }

        if isinstance(bearish_div, dict):
            try:
                t_bear = int(bearish_div.get('time', 0) or 0)
            except Exception:
                t_bear = 0
            if t_bear > 0:
                bearish_sig = {
                    'time': t_bear,
                    'price': bearish_div.get('price', 0),
                    'strength': bearish_div.get('strength', ''),
                }

        sig_txt = '-'
        sig_t = 0
        if t_bull <= 0 and t_bear <= 0:
            sig_txt = '-'
            sig_t = 0
        elif t_bull >= t_bear:
            sig_txt = f"{tf} 多"
            sig_t = t_bull
        else:
            sig_txt = f"{tf} 空"
            sig_t = t_bear

        with self._symbol_signal_lock:
            self._symbol_signal_cache[sym] = {
                'signal': sig_txt,
                'time': int(sig_t or 0),
                'bullish': bullish_sig,
                'bearish': bearish_sig,
                'updated_at': time.time(),
            }

        try:
            if force_refresh:
                self._log(f"✅ 1U 背离已更新: {sym} {sig_txt}")
        except Exception:
            pass

    def _manual_refresh_kline_and_divergence(self) -> None:
        symbols_checked = []
        try:
            symbols_checked = self._left_get_checked_symbols()
        except Exception:
            symbols_checked = []
        symbols = symbols_checked or self._get_all_symbols_from_table()
        symbols = [fix_symbol(s) for s in (symbols or []) if fix_symbol(s)]
        if not symbols:
            try:
                self._log("ℹ️ 1U 手工刷新K线：当前没有币种")
            except Exception:
                pass
            return

        with self._div_scan_lock:
            self._div_force_refresh_queue = list(symbols)

        try:
            self._log(f"🧵 1U 手工刷新K线已提交: {len(symbols)} 个币种，将按>=5秒节流逐个刷新")
        except Exception:
            pass

        try:
            self._start_divergence_scan(reason='manual_refresh')
        except Exception:
            pass


    def _save_settings(self) -> None:
        try:
            self._settings["symbols"] = self._get_all_symbols_from_table()
        except Exception:
            pass

        try:
            if hasattr(self, 'combo_div_tf') and self.combo_div_tf is not None:
                self._settings['divergence_timeframe'] = str(self.combo_div_tf.currentText() or '4h')
        except Exception:
            pass

        try:
            self._settings['auto_order_disabled_symbols'] = sorted(list(set([str(s).upper().strip() for s in (self._auto_order_disabled or set()) if s])))
        except Exception:
            pass

        try:
            if hasattr(self, 'chk_allow_long') and self.chk_allow_long is not None:
                self._settings['allow_long'] = bool(self.chk_allow_long.isChecked())
            if hasattr(self, 'chk_allow_short') and self.chk_allow_short is not None:
                self._settings['allow_short'] = bool(self.chk_allow_short.isChecked())
        except Exception:
            pass

        try:
            if self._parent and hasattr(self._parent, "db_manager") and self._parent.db_manager:
                import json

                self._parent.db_manager.save_strategy_config(
                    "oneu_leverage_rebalance", json.dumps(self._settings or {}, ensure_ascii=False)
                )
        except Exception:
            pass
