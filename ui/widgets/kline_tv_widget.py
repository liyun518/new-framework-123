# -*- coding: utf-8 -*-

import json
import os
import sys
from typing import Any, Dict, List, Optional

from PyQt5.QtCore import QThread, pyqtSignal, Qt
from PyQt5.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QComboBox,
    QSpinBox,
    QPushButton,
    QCheckBox,
)


class _KlineLoadThread(QThread):
    result = pyqtSignal(list)
    error = pyqtSignal(str)

    def __init__(self, kline_analyzer, symbol: str, interval: str, limit: int):
        super().__init__()
        self._kline_analyzer = kline_analyzer
        self._symbol = symbol
        self._interval = interval
        self._limit = limit

    def run(self):
        try:
            klines = self._kline_analyzer.fetch_klines(self._symbol, self._interval, self._limit)
            if not isinstance(klines, list):
                klines = []
            self.result.emit(klines)
        except Exception as e:
            self.error.emit(str(e))


class KlineTVWidget(QWidget):
    def __init__(self, kline_analyzer, parent=None):
        super().__init__(parent)
        self._kline_analyzer = kline_analyzer
        self._parent = parent

        self._web = None
        self._web_ready = False
        self._pending_series_data: Optional[List[Dict[str, Any]]] = None
        
        # 布林线参数
        self._boll_enabled = False
        self._boll_length = 20
        self._boll_stddev = 2.0
        
        # 背离分析器（可选）
        self._divergence_analyzer = None
        self._divergence_enabled = False

        self._init_ui()

    def _init_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(6)

        bar.addWidget(QLabel("币种"))
        self.ed_symbol = QLineEdit()
        self.ed_symbol.setPlaceholderText("BTCUSDT")
        # 从主窗口获取第一个持仓币种作为默认值
        default_symbol = self._get_first_position_symbol()
        self.ed_symbol.setText(default_symbol if default_symbol else "BTCUSDT")
        self.ed_symbol.setFixedWidth(120)
        bar.addWidget(self.ed_symbol)
        
        # 刷新币种按钮
        btn_refresh_symbol = QPushButton("↻")
        btn_refresh_symbol.setToolTip("刷新为第一个持仓币种")
        btn_refresh_symbol.setFixedWidth(30)
        btn_refresh_symbol.clicked.connect(self._refresh_symbol)
        bar.addWidget(btn_refresh_symbol)

        bar.addWidget(QLabel("周期"))
        self.combo_interval = QComboBox()
        self.combo_interval.addItems(["1m", "3m", "5m", "15m", "30m", "1h", "4h", "1d", "1w"])
        self.combo_interval.setCurrentText("15m")  # 默认15m，匹配布林线默认规则
        self.combo_interval.setFixedWidth(70)
        bar.addWidget(self.combo_interval)

        bar.addWidget(QLabel("数量"))
        self.spin_limit = QSpinBox()
        self.spin_limit.setRange(20, 500)
        self.spin_limit.setValue(200)
        self.spin_limit.setFixedWidth(70)
        bar.addWidget(self.spin_limit)
        
        # 布林线显示选项
        self.chk_show_boll = QCheckBox("布林线")
        self.chk_show_boll.setChecked(False)
        self.chk_show_boll.stateChanged.connect(self._on_boll_checkbox_changed)
        bar.addWidget(self.chk_show_boll)
        
        # 背离显示选项
        self.chk_show_divergence = QCheckBox("背离信号")
        self.chk_show_divergence.setChecked(False)
        self.chk_show_divergence.stateChanged.connect(self._on_divergence_checkbox_changed)
        bar.addWidget(self.chk_show_divergence)

        self.btn_refresh = QPushButton("刷新")
        self.btn_refresh.clicked.connect(self.refresh)
        bar.addWidget(self.btn_refresh)

        self.lbl_status = QLabel("")
        self.lbl_status.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        bar.addWidget(self.lbl_status, 1)

        root.addLayout(bar)

        try:
            from PyQt5.QtWebEngineWidgets import QWebEngineView
        except Exception as e:
            fallback = QLabel(
                "缺少 PyQtWebEngine，无法显示TradingView图表。请安装 PyQtWebEngine 后重启。"
                f"\n\n当前 Python: {sys.executable}"
                f"\n错误信息: {e}"
            )
            fallback.setWordWrap(True)
            root.addWidget(fallback, 1)
            return

        self._web = QWebEngineView()
        root.addWidget(self._web, 1)

        html_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "resources", "kline_tv_page.html")
        html_path = os.path.abspath(html_path)

        self._web.loadFinished.connect(self._on_web_load_finished)
        self._web.setUrl(self._to_file_url(html_path))

    def _to_file_url(self, abs_path: str):
        from PyQt5.QtCore import QUrl

        return QUrl.fromLocalFile(abs_path)

    def _on_web_load_finished(self, ok: bool):
        self._web_ready = bool(ok)
        if not self._web_ready:
            self._set_status("图表加载失败")
            return

        if self._pending_series_data is not None:
            self._push_to_chart(self._pending_series_data)
            self._pending_series_data = None

    def _set_status(self, text: str):
        try:
            self.lbl_status.setText(text)
        except Exception:
            pass

    def refresh(self):
        symbol = (self.ed_symbol.text() or "").strip()
        if not symbol:
            self._set_status("请输入币种")
            return

        interval = self.combo_interval.currentText()
        limit = int(self.spin_limit.value())

        self.btn_refresh.setEnabled(False)
        self._set_status("加载中...")

        self._t = _KlineLoadThread(self._kline_analyzer, symbol, interval, limit)
        self._t.result.connect(self._on_klines_loaded)
        self._t.error.connect(self._on_klines_error)
        self._t.finished.connect(lambda: self.btn_refresh.setEnabled(True))
        self._t.start()

    def _on_klines_error(self, msg: str):
        self._set_status(f"加载失败: {msg}")

    def _on_klines_loaded(self, klines: list):
        series = self._convert_klines_to_series(klines)
        if not series:
            self._set_status("无数据")
            return

        self._set_status(f"已加载 {len(series)} 根")
        
        # 保存原始K线数据用于布林线计算
        self._last_klines = klines

        if not self._web or not self._web_ready:
            self._pending_series_data = series
            return

        self._push_to_chart(series)

    def _push_to_chart(self, series: List[Dict[str, Any]]):
        if not self._web:
            return

        # 传递K线数据
        payload = json.dumps(series, ensure_ascii=False)
        js = f"window.__py_setSeriesData && window.__py_setSeriesData({payload});"
        self._web.page().runJavaScript(js)
        
        # 如果启用布林线，计算并传递布林线数据
        if self._boll_enabled and hasattr(self, '_last_klines') and self._last_klines:
            boll_data = self._calculate_bollinger_bands(self._last_klines)
            if boll_data:
                boll_payload = json.dumps(boll_data, ensure_ascii=False)
                boll_js = f"window.__py_setBollData && window.__py_setBollData({boll_payload});"
                self._web.page().runJavaScript(boll_js)
        else:
            # 清除布林线
            clear_js = "window.__py_clearBollData && window.__py_clearBollData();"
            self._web.page().runJavaScript(clear_js)
        
        # 如果启用背离，计算并传递背离数据
        if self._divergence_enabled and self._divergence_analyzer:
            symbol = (self.ed_symbol.text() or "").strip()
            timeframe = self.combo_interval.currentText()
            
            if symbol:
                try:
                    divergence_data = self._divergence_analyzer.detect_divergence(
                        symbol, timeframe, limit=500
                    )
                    
                    if divergence_data:
                        bullish_count = len(divergence_data.get('bullish', []))
                        bearish_count = len(divergence_data.get('bearish', []))
                        
                        if bullish_count > 0 or bearish_count > 0:
                            print(f"✅ [背离] {symbol} {timeframe}: 底背离={bullish_count}, 顶背离={bearish_count}")
                        
                        div_payload = json.dumps(divergence_data, ensure_ascii=False)
                        div_js = f"window.__py_setDivergenceMarkers && window.__py_setDivergenceMarkers({div_payload});"
                        self._web.page().runJavaScript(div_js)
                except Exception as e:
                    print(f"❌ [背离显示] 错误: {e}")
        else:
            # 清除背离标记
            clear_js = "window.__py_clearDivergenceMarkers && window.__py_clearDivergenceMarkers();"
            self._web.page().runJavaScript(clear_js)

    def _on_boll_checkbox_changed(self, state):
        """布林线复选框变化回调"""
        self._boll_enabled = bool(state)
        
        # 从主窗口加载布林线参数
        self._load_boll_params_from_parent()
        
        # 重新刷新图表
        if hasattr(self, '_last_klines') and self._last_klines:
            self._on_klines_loaded(self._last_klines)
    
    def _on_divergence_checkbox_changed(self, state):
        """背离复选框变化回调"""
        self._divergence_enabled = bool(state)
        
        # 重新刷新图表
        if hasattr(self, '_last_klines') and self._last_klines:
            self._on_klines_loaded(self._last_klines)
    
    def set_divergence_analyzer(self, analyzer):
        """设置背离分析器（外部注入）"""
        self._divergence_analyzer = analyzer
        print("[K线图] 背离分析器已设置")
    
    def _refresh_symbol(self):
        """刷新币种为第一个持仓币种"""
        symbol = self._get_first_position_symbol()
        if symbol:
            self.ed_symbol.setText(symbol)
            self._set_status(f"已更新为: {symbol}")
        else:
            self._set_status("无持仓币种")
    
    def _get_first_position_symbol(self) -> Optional[str]:
        """从主窗口获取第一个持仓币种"""
        try:
            if self._parent and hasattr(self._parent, 'position_manager'):
                positions = self._parent.position_manager.get_positions()
                if positions and len(positions) > 0:
                    # 获取第一个持仓的币种
                    first_pos = positions[0]
                    if isinstance(first_pos, dict):
                        symbol = first_pos.get('symbol')
                        if symbol:
                            return str(symbol).upper()
        except Exception:
            pass
        return None
    
    def _load_boll_params_from_parent(self):
        """从主窗口的自动化设置加载布林线参数"""
        try:
            if self._parent and hasattr(self._parent, '_automation_settings'):
                settings = self._parent._automation_settings
                if isinstance(settings, dict):
                    self._boll_length = int(settings.get('boll_length', 20) or 20)
                    self._boll_stddev = float(settings.get('boll_stddev', 2.0) or 2.0)
        except Exception:
            self._boll_length = 20
            self._boll_stddev = 2.0
    
    def _calculate_bollinger_bands(self, klines: list) -> Optional[Dict]:
        """计算布林带"""
        try:
            if not klines or len(klines) < self._boll_length:
                return None
            
            import numpy as np
            
            # 提取收盘价
            closes = []
            for k in klines:
                if isinstance(k, (list, tuple)) and len(k) >= 5:
                    closes.append(float(k[4]))
            
            if len(closes) < self._boll_length:
                return None
            
            # 计算布林带
            boll_data = {
                'upper': [],
                'mid': [],
                'lower': [],
                'times': []
            }
            
            for i in range(len(closes)):
                if i < self._boll_length - 1:
                    continue
                
                window = closes[i - self._boll_length + 1:i + 1]
                mid = float(np.mean(window))
                std = float(np.std(window))
                upper = mid + self._boll_stddev * std
                lower = mid - self._boll_stddev * std
                
                ts_ms = int(klines[i][0])
                boll_data['times'].append(int(ts_ms / 1000))
                boll_data['upper'].append(upper)
                boll_data['mid'].append(mid)
                boll_data['lower'].append(lower)
            
            return boll_data
        except Exception:
            return None
    
    def _convert_klines_to_series(self, klines: list) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        try:
            for k in klines:
                if not isinstance(k, (list, tuple)) or len(k) < 6:
                    continue
                ts_ms = int(k[0])
                out.append(
                    {
                        "time": int(ts_ms / 1000),
                        "open": float(k[1]),
                        "high": float(k[2]),
                        "low": float(k[3]),
                        "close": float(k[4]),
                        "volume": float(k[5]),
                    }
                )
        except Exception:
            return []
        return out
