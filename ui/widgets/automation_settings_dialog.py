# -*- coding: utf-8 -*-
"""
自动化设置弹窗 - 包含自动平仓、跟踪/止损/止盈、触发条件等设置
"""

from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QPushButton, QDoubleSpinBox, QSpinBox,
    QCheckBox, QGroupBox, QFrame, QWidget, QComboBox,
    QColorDialog, QSizePolicy, QButtonGroup, QScrollArea
)
from PyQt5.QtCore import Qt, pyqtSignal, QTimer
from PyQt5.QtGui import QColor

import json


class ToggleSwitch(QWidget):
    """开关组件"""
    
    toggled = pyqtSignal(bool)
    
    def __init__(self, text: str = "", checked: bool = False, parent=None):
        super().__init__(parent)
        self._checked = checked
        self._text = text
        self._setup_ui()
    
    def _setup_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        
        self._switch = QFrame()
        self._switch.setFixedSize(36, 20)
        self._switch.setCursor(Qt.PointingHandCursor)
        self._update_style()
        
        self._label = QLabel(self._text)
        self._label.setStyleSheet("color: #6B7280; font-size: 12px;")

        layout.addWidget(self._switch)
        layout.addWidget(self._label)
        try:
            self._switch.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            self._label.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        except Exception:
            pass
    
    def _update_style(self):
        if self._checked:
            self._switch.setStyleSheet("""
                QFrame {
                    background-color: #c7d2fe;
                    border: 1px solid #b6c2fb;
                    border-radius: 10px;
                }
            """)
        else:
            self._switch.setStyleSheet("""
                QFrame {
                    background-color: #e5e7eb;
                    border: 1px solid #E6E8EC;
                    border-radius: 10px;
                }
            """)
    
    def mousePressEvent(self, event):
        self._checked = not self._checked
        self._update_style()
        self.toggled.emit(self._checked)
    
    def isChecked(self) -> bool:
        return self._checked
    
    def setChecked(self, checked: bool):
        self._checked = checked
        self._update_style()


class AutomationSettingsDialog(QDialog):
    """自动化设置弹窗"""
    
    settings_applied = pyqtSignal(dict)
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self._apply_timer = None
        self._loading_settings = False
        self._auto_apply_enabled = False
        self.setWindowTitle("自动化设置")
        self.setMinimumWidth(1320)
        self.setMinimumHeight(820)
        self.resize(1320, 860)
        self.setModal(True)
        self._setup_ui()
        self._apply_style()
    
    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(4)  # 縮小spacing
        layout.setContentsMargins(4, 4, 4, 4)  # 縮小margins

        scroll = QScrollArea(self)
        try:
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
        except Exception:
            pass

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setSpacing(4)  # 縮小spacing
        content_layout.setContentsMargins(0, 0, 0, 0)
        try:
            content_layout.setAlignment(Qt.AlignTop)
        except Exception:
            pass

        try:
            scroll.setWidget(content)
        except Exception:
            pass
        
        # 主网格：1列（更紧凑）
        main_grid = QGridLayout()
        main_grid.setSpacing(4)
        try:
            main_grid.setContentsMargins(0, 0, 0, 0)
            main_grid.setRowStretch(0, 0)
            main_grid.setRowStretch(1, 0)
            main_grid.setRowStretch(2, 0)
        except Exception:
            pass

        auto_close_group = QGroupBox("自动化设置")
        auto_close_layout = QVBoxLayout(auto_close_group)
        auto_close_layout.setSpacing(4)
        auto_close_layout.setContentsMargins(6, 6, 6, 6)
        try:
            auto_close_group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        except Exception:
            pass

        def _mk_lbl(t: str) -> QLabel:
            lb = QLabel(str(t))
            try:
                lb.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            except Exception:
                pass
            return lb

        def _mk_row() -> QHBoxLayout:
            rw = QHBoxLayout()
            rw.setContentsMargins(0, 0, 0, 0)
            rw.setSpacing(6)
            return rw

        def _add_gap(rw: QHBoxLayout):
            try:
                rw.addSpacing(8)
            except Exception:
                pass

        def _fix(w, width: int):
            try:
                w.setFixedWidth(int(width))
                w.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
                try:
                    if hasattr(w, 'setKeyboardTracking'):
                        w.setKeyboardTracking(False)
                except Exception:
                    pass
            except Exception:
                pass

        def _fix_cb(cb: QCheckBox, w: int = 54):
            try:
                cb.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
                cb.setFixedWidth(int(w))
            except Exception:
                pass

        def _with_unit(w, unit: str) -> QWidget:
            ww = QWidget()
            ly = QHBoxLayout(ww)
            ly.setContentsMargins(0, 0, 0, 0)
            ly.setSpacing(3)
            ly.addWidget(w)
            ly.addWidget(_mk_lbl(unit))
            return ww

        # 启用（默认关闭）
        enable_roww = QWidget()
        enable_row = _mk_row()
        enable_row.setSpacing(4)
        enable_roww.setLayout(enable_row)
        try:
            enable_roww.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        except Exception:
            pass
        self.chk_auto_enabled = QCheckBox("启用")
        self.chk_auto_enabled.setChecked(False)
        _fix_cb(self.chk_auto_enabled, 54)
        enable_row.addWidget(self.chk_auto_enabled)
        auto_close_layout.addWidget(enable_roww)

        # 行1：触发监控 最大监控 跟踪委托激活价 回调率 止损金额 止盈金额（两列模式下自动提行）
        row1w = QWidget()
        row1 = QGridLayout(row1w)
        row1.setContentsMargins(0, 0, 0, 0)
        row1.setHorizontalSpacing(6)
        row1.setVerticalSpacing(4)
        try:
            row1w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        except Exception:
            pass

        self.spin_trigger_threshold = QDoubleSpinBox()
        self.spin_trigger_threshold.setRange(0.1, 1000)
        self.spin_trigger_threshold.setValue(0.8)
        self.spin_trigger_threshold.setSuffix("")
        _fix(self.spin_trigger_threshold, 70)

        self.spin_max_monitor = QSpinBox()
        self.spin_max_monitor.setRange(1, 200)
        self.spin_max_monitor.setValue(50)
        _fix(self.spin_max_monitor, 58)

        self.spin_trailing_profit = QDoubleSpinBox()
        self.spin_trailing_profit.setRange(0.1, 1000)
        self.spin_trailing_profit.setValue(2.0)
        self.spin_trailing_profit.setSuffix("")
        _fix(self.spin_trailing_profit, 70)

        self.spin_callback_rate = QDoubleSpinBox()
        self.spin_callback_rate.setRange(0.1, 20)
        self.spin_callback_rate.setValue(0.5)
        self.spin_callback_rate.setSuffix("")
        _fix(self.spin_callback_rate, 62)

        self.spin_stop_loss = QDoubleSpinBox()
        self.spin_stop_loss.setRange(0.1, 1000)
        self.spin_stop_loss.setValue(1.0)
        self.spin_stop_loss.setSuffix("")
        _fix(self.spin_stop_loss, 70)

        self.spin_take_profit = QDoubleSpinBox()
        self.spin_take_profit.setRange(0.1, 1000)
        self.spin_take_profit.setValue(2.0)
        self.spin_take_profit.setSuffix("")
        _fix(self.spin_take_profit, 70)

        w_trigger_u = _with_unit(self.spin_trigger_threshold, 'U')
        w_trailing_u = _with_unit(self.spin_trailing_profit, 'U')
        w_callback_pct = _with_unit(self.spin_callback_rate, '%')
        w_stop_u = _with_unit(self.spin_stop_loss, 'U')
        w_take_u = _with_unit(self.spin_take_profit, 'U')

        row1.addWidget(_mk_lbl("触发监控"), 0, 0)
        row1.addWidget(w_trigger_u, 0, 1)
        row1.addWidget(_mk_lbl("最大监控"), 0, 2)
        row1.addWidget(self.spin_max_monitor, 0, 3)
        row1.addWidget(_mk_lbl("跟踪激活价"), 0, 4)
        row1.addWidget(w_trailing_u, 0, 5)

        row1.addWidget(_mk_lbl("回调率"), 1, 0)
        row1.addWidget(w_callback_pct, 1, 1)
        row1.addWidget(_mk_lbl("止损金额"), 1, 2)
        row1.addWidget(w_stop_u, 1, 3)
        row1.addWidget(_mk_lbl("止盈金额"), 1, 4)
        row1.addWidget(w_take_u, 1, 5)
        auto_close_layout.addWidget(row1w)

        # ========== 触发条件（合并在同一块） ==========
        self.lbl_trigger_title = QLabel("触发条件")
        try:
            self.lbl_trigger_title.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            self.lbl_trigger_title.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        except Exception:
            pass
        auto_close_layout.addWidget(self.lbl_trigger_title)

        try:
            self.lbl_trigger_rule = QLabel("规则：启用的条件必须方向一致（都指向多 / 都指向空），否则不触发")
            auto_close_layout.addWidget(self.lbl_trigger_rule)
        except Exception:
            pass

        # K线图箱体：标题一行，参数一行（全部左对齐）
        box_title_roww = QWidget()
        box_title_row = _mk_row()
        box_title_row.setSpacing(6)
        box_title_roww.setLayout(box_title_row)
        try:
            box_title_roww.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        except Exception:
            pass
        self.lbl_box_title = QLabel("K线图箱体")
        try:
            self.lbl_box_title.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            self.lbl_box_title.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        except Exception:
            pass
        self.chk_box_enabled = QCheckBox("启用")
        self.chk_box_enabled.setChecked(False)
        _fix_cb(self.chk_box_enabled, 54)
        box_title_row.addWidget(self.lbl_box_title)
        _add_gap(box_title_row)
        box_title_row.addWidget(self.chk_box_enabled)
        auto_close_layout.addWidget(box_title_roww)

        box_roww = QWidget()
        box_row = _mk_row()
        box_row.setSpacing(4)
        box_roww.setLayout(box_row)
        try:
            box_roww.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        except Exception:
            pass

        self.spin_box_near_res_pct = QDoubleSpinBox()
        self.spin_box_near_res_pct.setRange(1, 100)
        self.spin_box_near_res_pct.setValue(80)
        self.spin_box_near_res_pct.setDecimals(0)
        self.spin_box_near_res_pct.setSingleStep(1)
        self.spin_box_near_res_pct.setSuffix("")
        try:
            self.spin_box_near_res_pct.setToolTip("靠近箱体上沿(压力)的程度。越大越靠近上沿；80 表示进入距离上沿约 20% 的区域才会给出方向。")
        except Exception:
            pass
        _fix(self.spin_box_near_res_pct, 60)

        self.spin_box_near_sup_pct = QDoubleSpinBox()
        self.spin_box_near_sup_pct.setRange(1, 100)
        self.spin_box_near_sup_pct.setValue(80)
        self.spin_box_near_sup_pct.setDecimals(0)
        self.spin_box_near_sup_pct.setSingleStep(1)
        self.spin_box_near_sup_pct.setSuffix("")
        try:
            self.spin_box_near_sup_pct.setToolTip("靠近箱体下沿(支撑)的程度。越大越靠近下沿；80 表示进入距离下沿约 20% 的区域才会给出方向。")
        except Exception:
            pass
        _fix(self.spin_box_near_sup_pct, 60)

        self.spin_box_fuzzy_precision_pct = QDoubleSpinBox()
        self.spin_box_fuzzy_precision_pct.setRange(0, 100)
        self.spin_box_fuzzy_precision_pct.setValue(100)
        self.spin_box_fuzzy_precision_pct.setDecimals(0)
        self.spin_box_fuzzy_precision_pct.setSingleStep(1)
        self.spin_box_fuzzy_precision_pct.setSuffix("")
        try:
            self.spin_box_fuzzy_precision_pct.setToolTip("信号严格度：100=只在靠近上下沿时才给方向；0=箱体中间也会强制给方向(按 50/50)。")
        except Exception:
            pass
        _fix(self.spin_box_fuzzy_precision_pct, 64)

        self.combo_box_signal_mode = QComboBox()
        try:
            self.combo_box_signal_mode.addItem('边界', 'boundary')
            self.combo_box_signal_mode.addItem('反转', 'reversal')
        except Exception:
            pass
        try:
            self.combo_box_signal_mode.setCurrentIndex(0)
        except Exception:
            pass
        try:
            self.combo_box_signal_mode.setToolTip("边界：靠近上沿看空/靠近下沿看多；反转：识别顶底反转后给方向。")
        except Exception:
            pass
        _fix(self.combo_box_signal_mode, 64)

        self.spin_box_rev_lookback = QSpinBox()
        self.spin_box_rev_lookback.setRange(20, 500)
        self.spin_box_rev_lookback.setValue(80)
        _fix(self.spin_box_rev_lookback, 64)

        self.spin_box_rev_zone_pct = QDoubleSpinBox()
        self.spin_box_rev_zone_pct.setRange(0.1, 20.0)
        self.spin_box_rev_zone_pct.setDecimals(2)
        self.spin_box_rev_zone_pct.setValue(2.0)
        self.spin_box_rev_zone_pct.setSuffix('')
        _fix(self.spin_box_rev_zone_pct, 64)

        self.spin_box_rev_pullback_pct = QDoubleSpinBox()
        self.spin_box_rev_pullback_pct.setRange(0.1, 20.0)
        self.spin_box_rev_pullback_pct.setDecimals(2)
        self.spin_box_rev_pullback_pct.setValue(0.6)
        self.spin_box_rev_pullback_pct.setSuffix('')
        _fix(self.spin_box_rev_pullback_pct, 64)

        w_box_res = _with_unit(self.spin_box_near_res_pct, '%')
        w_box_sup = _with_unit(self.spin_box_near_sup_pct, '%')
        w_box_fp = _with_unit(self.spin_box_fuzzy_precision_pct, '%')
        w_box_zone = _with_unit(self.spin_box_rev_zone_pct, '%')
        w_box_pull = _with_unit(self.spin_box_rev_pullback_pct, '%')

        self.spin_box_rev_confirm_bars = QSpinBox()
        self.spin_box_rev_confirm_bars.setRange(0, 8)
        self.spin_box_rev_confirm_bars.setValue(2)
        _fix(self.spin_box_rev_confirm_bars, 64)

        box_row.addWidget(_mk_lbl("靠近上沿"))
        box_row.addWidget(w_box_res)
        _add_gap(box_row)
        box_row.addWidget(_mk_lbl("靠近下沿"))
        box_row.addWidget(w_box_sup)
        _add_gap(box_row)
        box_row.addWidget(_mk_lbl("严格度"))
        box_row.addWidget(w_box_fp)
        _add_gap(box_row)
        box_row.addWidget(_mk_lbl("模式"))
        box_row.addWidget(self.combo_box_signal_mode)
        auto_close_layout.addWidget(box_roww)

        box2_roww = QWidget()
        box2_row = _mk_row()
        box2_row.setSpacing(4)
        box2_roww.setLayout(box2_row)
        try:
            box2_roww.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        except Exception:
            pass
        box2_row.addWidget(_mk_lbl("回看"))
        box2_row.addWidget(self.spin_box_rev_lookback)
        _add_gap(box2_row)
        box2_row.addWidget(_mk_lbl("区间"))
        box2_row.addWidget(w_box_zone)
        _add_gap(box2_row)
        box2_row.addWidget(_mk_lbl("回撤"))
        box2_row.addWidget(w_box_pull)
        _add_gap(box2_row)
        box2_row.addWidget(_mk_lbl("确认"))
        box2_row.addWidget(self.spin_box_rev_confirm_bars)
        auto_close_layout.addWidget(box2_roww)

        # 周期选择（4选1）：单独一行，避免与趋势/盈亏挤在一起
        tf_roww = QWidget()
        tf_row = _mk_row()
        tf_row.setSpacing(4)
        tf_roww.setLayout(tf_row)
        try:
            tf_roww.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        except Exception:
            pass

        self.chk_kline_1h = QCheckBox("1H")
        self.chk_kline_4h = QCheckBox("4H")
        self.chk_kline_1d = QCheckBox("D")
        self.chk_kline_1w = QCheckBox("W")
        self.chk_kline_1h.setChecked(True)
        _fix_cb(self.chk_kline_1h, 42)
        _fix_cb(self.chk_kline_4h, 42)
        _fix_cb(self.chk_kline_1d, 36)
        _fix_cb(self.chk_kline_1w, 36)

        self.chk_trend_enabled = QCheckBox("启用")
        self.chk_trend_enabled.setChecked(False)
        _fix_cb(self.chk_trend_enabled, 54)
        self.chk_trend_long = QCheckBox("多")
        self.chk_trend_short = QCheckBox("空")
        _fix_cb(self.chk_trend_long, 38)
        _fix_cb(self.chk_trend_short, 38)

        self.chk_pnl_trend_enabled = QCheckBox("启用")
        self.chk_pnl_trend_enabled.setChecked(False)
        _fix_cb(self.chk_pnl_trend_enabled, 86)

        tf_row.addWidget(_mk_lbl("周期"))
        tf_row.addWidget(self.chk_kline_1h)
        tf_row.addWidget(self.chk_kline_4h)
        tf_row.addWidget(self.chk_kline_1d)
        tf_row.addWidget(self.chk_kline_1w)
        auto_close_layout.addWidget(tf_roww)

        # 人工趋势：单独一行
        trend_roww = QWidget()
        trend_row = _mk_row()
        trend_row.setSpacing(4)
        trend_roww.setLayout(trend_row)
        try:
            trend_roww.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        except Exception:
            pass
        trend_row.addWidget(_mk_lbl("人工趋势"))
        trend_row.addWidget(self.chk_trend_enabled)
        trend_row.addWidget(self.chk_trend_long)
        trend_row.addWidget(self.chk_trend_short)
        trend_row.addStretch()
        auto_close_layout.addWidget(trend_roww)

        # 盈亏趋势：单独一行
        pnl_roww = QWidget()
        pnl_row = _mk_row()
        pnl_row.setSpacing(4)
        pnl_roww.setLayout(pnl_row)
        try:
            pnl_roww.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        except Exception:
            pass
        pnl_row.addWidget(_mk_lbl("币对趋势"))
        pnl_row.addWidget(self.chk_pnl_trend_enabled)
        pnl_row.addStretch()
        auto_close_layout.addWidget(pnl_roww)

        try:
            self.lbl_tf_tip = QLabel("说明：箱体/布林线使用同一周期（只能选一个）；启用的条件必须方向一致才触发")
            auto_close_layout.addWidget(self.lbl_tf_tip)
        except Exception:
            pass

        # 布林高频启用 + 核心参数（仅保留高频方案；旧布林回归/反转已移除）
        boll_roww = QWidget()
        boll_row = _mk_row()
        boll_row.setSpacing(4)
        boll_roww.setLayout(boll_row)
        try:
            boll_roww.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        except Exception:
            pass
        self.chk_boll_enabled = QCheckBox("布林高频")
        self.chk_boll_enabled.setChecked(False)
        _fix_cb(self.chk_boll_enabled, 84)

        try:
            self.chk_boll_enabled.setToolTip('勾选后：启用“布林高频平一腿(2U)”方案。需要同时勾选顶部“启用”才会开始自动工作。')
        except Exception:
            pass

        self.spin_boll_length = QSpinBox()
        self.spin_boll_length.setRange(5, 200)
        self.spin_boll_length.setValue(20)
        _fix(self.spin_boll_length, 58)

        self.spin_boll_stddev = QDoubleSpinBox()
        self.spin_boll_stddev.setRange(0.5, 6.0)
        self.spin_boll_stddev.setDecimals(2)
        self.spin_boll_stddev.setSingleStep(0.1)
        self.spin_boll_stddev.setValue(2.0)
        _fix(self.spin_boll_stddev, 58)

        boll_row.addWidget(self.chk_boll_enabled)
        boll_row.addWidget(_mk_lbl("周期长度(N)"))
        boll_row.addWidget(self.spin_boll_length)
        _add_gap(boll_row)
        boll_row.addWidget(_mk_lbl("标准差倍数"))
        boll_row.addWidget(self.spin_boll_stddev)
        boll_row.addStretch()
        auto_close_layout.addWidget(boll_roww)

        boll_hf_group = QGroupBox('布林高频平一腿 (2U)')
        boll_hf_layout = QVBoxLayout(boll_hf_group)
        boll_hf_layout.setSpacing(4)
        boll_hf_layout.setContentsMargins(6, 6, 6, 6)

        self.combo_boll_exec_tf = QComboBox()
        try:
            self.combo_boll_exec_tf.addItem('15m(高频)', '15m')
            self.combo_boll_exec_tf.addItem('30m', '30m')
            self.combo_boll_exec_tf.addItem('1h(低频)', '1h')
        except Exception:
            pass
        try:
            self.combo_boll_exec_tf.setCurrentIndex(0)
        except Exception:
            pass
        _fix(self.combo_boll_exec_tf, 84)

        self.combo_boll_filter_tf = QComboBox()
        try:
            self.combo_boll_filter_tf.addItem('不过滤', 'none')
            self.combo_boll_filter_tf.addItem('1h过滤', '1h')
            self.combo_boll_filter_tf.addItem('4h过滤', '4h')
        except Exception:
            pass
        try:
            self.combo_boll_filter_tf.setCurrentIndex(1)
        except Exception:
            pass
        _fix(self.combo_boll_filter_tf, 84)

        self.spin_boll_bw_min_exec = QDoubleSpinBox()
        self.spin_boll_bw_min_exec.setRange(0.0, 20.0)
        self.spin_boll_bw_min_exec.setDecimals(2)
        self.spin_boll_bw_min_exec.setSingleStep(0.1)
        self.spin_boll_bw_min_exec.setValue(0.8)
        _fix(self.spin_boll_bw_min_exec, 64)

        self.spin_boll_bw_min_filter = QDoubleSpinBox()
        self.spin_boll_bw_min_filter.setRange(0.0, 20.0)
        self.spin_boll_bw_min_filter.setDecimals(2)
        self.spin_boll_bw_min_filter.setSingleStep(0.1)
        self.spin_boll_bw_min_filter.setValue(1.1)
        _fix(self.spin_boll_bw_min_filter, 64)

        self.spin_boll_touch_k = QDoubleSpinBox()
        self.spin_boll_touch_k.setRange(0.50, 1.00)
        self.spin_boll_touch_k.setDecimals(2)
        self.spin_boll_touch_k.setSingleStep(0.01)
        self.spin_boll_touch_k.setValue(0.96)
        _fix(self.spin_boll_touch_k, 64)

        self.spin_boll_confirm_n = QSpinBox()
        self.spin_boll_confirm_n.setRange(1, 6)
        self.spin_boll_confirm_n.setValue(1)
        _fix(self.spin_boll_confirm_n, 64)

        self.spin_boll_cooldown_sec = QSpinBox()
        self.spin_boll_cooldown_sec.setRange(0, 3600)
        self.spin_boll_cooldown_sec.setValue(90)
        _fix(self.spin_boll_cooldown_sec, 72)

        self.spin_boll_min_profit_u = QDoubleSpinBox()
        self.spin_boll_min_profit_u.setRange(0.0, 20.0)
        self.spin_boll_min_profit_u.setDecimals(2)
        self.spin_boll_min_profit_u.setSingleStep(0.01)
        self.spin_boll_min_profit_u.setValue(0.12)
        _fix(self.spin_boll_min_profit_u, 72)

        self.spin_boll_close_ratio_pct = QDoubleSpinBox()
        self.spin_boll_close_ratio_pct.setRange(100.0, 100.0)
        self.spin_boll_close_ratio_pct.setDecimals(0)
        self.spin_boll_close_ratio_pct.setSingleStep(10.0)
        self.spin_boll_close_ratio_pct.setValue(100.0)
        try:
            self.spin_boll_close_ratio_pct.setToolTip('当前版本仅支持 100%（完整平一腿）。')
        except Exception:
            pass
        _fix(self.spin_boll_close_ratio_pct, 72)

        self.chk_boll_mid_cross_exit = QCheckBox('中轨反穿也触发')
        self.chk_boll_mid_cross_exit.setChecked(True)
        try:
            self.chk_boll_mid_cross_exit.setToolTip('启用后：未触到上下轨也可在“反穿中轨”时触发平一腿，提高触发频率。')
        except Exception:
            pass

        self.spin_boll_trailing_profit_u = QDoubleSpinBox()
        self.spin_boll_trailing_profit_u.setRange(0.0, 20.0)
        self.spin_boll_trailing_profit_u.setDecimals(2)
        self.spin_boll_trailing_profit_u.setSingleStep(0.01)
        self.spin_boll_trailing_profit_u.setValue(0.12)
        _fix(self.spin_boll_trailing_profit_u, 72)

        self.spin_boll_callback_rate = QDoubleSpinBox()
        self.spin_boll_callback_rate.setRange(0.1, 20.0)
        self.spin_boll_callback_rate.setDecimals(2)
        self.spin_boll_callback_rate.setSingleStep(0.05)
        self.spin_boll_callback_rate.setValue(0.35)
        _fix(self.spin_boll_callback_rate, 72)

        self.spin_boll_stop_loss_u = QDoubleSpinBox()
        self.spin_boll_stop_loss_u.setRange(0.0, 20.0)
        self.spin_boll_stop_loss_u.setDecimals(2)
        self.spin_boll_stop_loss_u.setSingleStep(0.01)
        self.spin_boll_stop_loss_u.setValue(0.20)
        _fix(self.spin_boll_stop_loss_u, 72)

        hf1w = QWidget()
        hf1 = QGridLayout(hf1w)
        hf1.setContentsMargins(0, 0, 0, 0)
        hf1.setHorizontalSpacing(6)
        hf1.setVerticalSpacing(4)

        hf1.addWidget(_mk_lbl('执行周期'), 0, 0)
        hf1.addWidget(self.combo_boll_exec_tf, 0, 1)
        hf1.addWidget(_mk_lbl('过滤周期'), 0, 2)
        hf1.addWidget(self.combo_boll_filter_tf, 0, 3)
        hf1.addWidget(_mk_lbl('带宽≥'), 0, 4)
        hf1.addWidget(_with_unit(self.spin_boll_bw_min_exec, '%'), 0, 5)
        hf1.addWidget(_mk_lbl('过滤带宽≥'), 0, 6)
        hf1.addWidget(_with_unit(self.spin_boll_bw_min_filter, '%'), 0, 7)

        hf2w = QWidget()
        hf2 = QGridLayout(hf2w)
        hf2.setContentsMargins(0, 0, 0, 0)
        hf2.setHorizontalSpacing(6)
        hf2.setVerticalSpacing(4)

        hf2.addWidget(_mk_lbl('触轨阈值K'), 0, 0)
        hf2.addWidget(self.spin_boll_touch_k, 0, 1)
        hf2.addWidget(_mk_lbl('确认根数'), 0, 2)
        hf2.addWidget(self.spin_boll_confirm_n, 0, 3)
        hf2.addWidget(_mk_lbl('冷却'), 0, 4)
        hf2.addWidget(_with_unit(self.spin_boll_cooldown_sec, 's'), 0, 5)
        hf2.addWidget(_mk_lbl('最小盈利'), 0, 6)
        hf2.addWidget(_with_unit(self.spin_boll_min_profit_u, 'U'), 0, 7)

        hf2.addWidget(_mk_lbl('平仓比例'), 1, 0)
        hf2.addWidget(_with_unit(self.spin_boll_close_ratio_pct, '%'), 1, 1)

        hf3w = QWidget()
        hf3 = QGridLayout(hf3w)
        hf3.setContentsMargins(0, 0, 0, 0)
        hf3.setHorizontalSpacing(6)
        hf3.setVerticalSpacing(4)
        hf3.addWidget(self.chk_boll_mid_cross_exit, 0, 0, 1, 2)
        hf3.addWidget(_mk_lbl('平一腿后-跟踪触发'), 0, 2)
        hf3.addWidget(_with_unit(self.spin_boll_trailing_profit_u, 'U'), 0, 3)
        hf3.addWidget(_mk_lbl('回调'), 0, 4)
        hf3.addWidget(_with_unit(self.spin_boll_callback_rate, '%'), 0, 5)
        hf3.addWidget(_mk_lbl('止损'), 0, 6)
        hf3.addWidget(_with_unit(self.spin_boll_stop_loss_u, 'U'), 0, 7)

        boll_hf_layout.addWidget(hf1w)
        boll_hf_layout.addWidget(hf2w)
        boll_hf_layout.addWidget(hf3w)

        self._boll_hf_group = boll_hf_group
        auto_close_layout.addWidget(boll_hf_group)

        main_grid.addWidget(auto_close_group, 0, 0, 1, 1)

        # ========== 暴涨暴跌自动化配置（右列） ==========
        flash_group = QGroupBox("暴涨暴跌自动化配置")
        flash_layout = QVBoxLayout(flash_group)
        flash_layout.setSpacing(2)
        flash_layout.setContentsMargins(6, 4, 6, 4)
        try:
            flash_group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        except Exception:
            pass

        self.chk_flash_enabled = QCheckBox("生效")
        self.chk_flash_enabled.setChecked(False)
        _fix_cb(self.chk_flash_enabled, 54)
        self.spin_flash_ret_1m = QDoubleSpinBox()
        self.spin_flash_ret_1m.setRange(0.1, 50)
        self.spin_flash_ret_1m.setValue(0.7)
        self.spin_flash_ret_1m.setSuffix("")

        self.spin_flash_ret_3m = QDoubleSpinBox()
        self.spin_flash_ret_3m.setRange(0.1, 50)
        self.spin_flash_ret_3m.setValue(1.5)
        self.spin_flash_ret_3m.setSuffix("")

        quote_widget = QWidget()
        quote_layout = QHBoxLayout(quote_widget)
        quote_layout.setContentsMargins(0, 0, 0, 0)
        quote_layout.setSpacing(2)
        self.spin_flash_quote_vol_mult = QDoubleSpinBox()
        self.spin_flash_quote_vol_mult.setRange(1.0, 50)
        self.spin_flash_quote_vol_mult.setValue(2.4)
        self.spin_flash_quote_vol_mult.setDecimals(2)
        self.spin_flash_quote_vol_mult.setSingleStep(0.1)
        quote_layout.addWidget(self.spin_flash_quote_vol_mult)
        quote_layout.addWidget(QLabel("倍 (MA"))
        self.spin_flash_quote_vol_ma_n = QSpinBox()
        self.spin_flash_quote_vol_ma_n.setRange(10, 600)
        self.spin_flash_quote_vol_ma_n.setValue(60)
        quote_layout.addWidget(self.spin_flash_quote_vol_ma_n)
        quote_layout.addWidget(QLabel(")"))

        self.spin_flash_trailing_profit = QDoubleSpinBox()
        self.spin_flash_trailing_profit.setRange(0.1, 1000)
        self.spin_flash_trailing_profit.setValue(1.0)
        self.spin_flash_trailing_profit.setSuffix("")

        self.spin_flash_callback_rate = QDoubleSpinBox()
        self.spin_flash_callback_rate.setRange(0.1, 0.5)
        self.spin_flash_callback_rate.setDecimals(2)
        self.spin_flash_callback_rate.setSingleStep(0.05)
        self.spin_flash_callback_rate.setValue(0.5)
        self.spin_flash_callback_rate.setSuffix("")

        w_flash_ret_1m = _with_unit(self.spin_flash_ret_1m, '%')
        w_flash_ret_3m = _with_unit(self.spin_flash_ret_3m, '%')
        w_flash_trailing_u = _with_unit(self.spin_flash_trailing_profit, 'U')
        w_flash_cb_pct = _with_unit(self.spin_flash_callback_rate, '%')

        # 行1：生效 + 阈值1m + 阈值3m（紧凑）
        fx1w = QWidget()
        fx1 = QGridLayout(fx1w)
        fx1.setContentsMargins(0, 0, 0, 0)
        fx1.setHorizontalSpacing(6)
        fx1.setVerticalSpacing(2)
        _fix(self.spin_flash_ret_1m, 62)
        _fix(self.spin_flash_ret_3m, 62)
        fx1.addWidget(self.chk_flash_enabled, 0, 0)
        fx1.addWidget(_mk_lbl("阈值(1m)"), 0, 1)
        fx1.addWidget(w_flash_ret_1m, 0, 2)
        fx1.addWidget(_mk_lbl("阈值(3m)"), 0, 3)
        fx1.addWidget(w_flash_ret_3m, 0, 4)
        flash_layout.addWidget(fx1w)

        # 行2：成交额放大 + 平仓后跟踪（两行网格，避免两列时重叠）
        fx2w = QWidget()
        fx2 = QGridLayout(fx2w)
        fx2.setContentsMargins(0, 0, 0, 0)
        fx2.setHorizontalSpacing(6)
        fx2.setVerticalSpacing(2)
        _fix(self.spin_flash_quote_vol_mult, 62)
        _fix(self.spin_flash_quote_vol_ma_n, 58)
        _fix(self.spin_flash_trailing_profit, 70)
        _fix(self.spin_flash_callback_rate, 70)

        lb_qv = _mk_lbl("1m成交额放大")
        try:
            lb_qv.setToolTip("当 1m 成交额(quoteVolume) > MA(N) × 倍数 时，才满足成交额放大条件")
        except Exception:
            pass
        fx2.addWidget(lb_qv, 0, 0)
        fx2.addWidget(quote_widget, 0, 1, 1, 5)

        fx2.addWidget(_mk_lbl("平仓后跟踪"), 1, 0)
        fx2.addWidget(_mk_lbl("触发"), 1, 1)
        fx2.addWidget(w_flash_trailing_u, 1, 2)
        fx2.addWidget(_mk_lbl("回调"), 1, 3)
        fx2.addWidget(w_flash_cb_pct, 1, 4)
        flash_layout.addWidget(fx2w)

        flash_stoploss_roww = QWidget()
        flash_stoploss_row = QHBoxLayout(flash_stoploss_roww)
        flash_stoploss_row.setContentsMargins(0, 0, 0, 0)
        flash_stoploss_row.setSpacing(6)
        self.chk_auto_stoploss_enabled = QCheckBox("自动止损启动自动化")
        try:
            self.chk_auto_stoploss_enabled.setToolTip("勾选时：检测到系统自动止损成交后，为另一腿补跟踪委托；不勾选则不补")
        except Exception:
            pass
        self.chk_auto_stoploss_enabled.setChecked(False)
        flash_stoploss_row.addWidget(self.chk_auto_stoploss_enabled)
        flash_stoploss_row.addStretch()
        flash_layout.addLayout(flash_stoploss_row)

        main_grid.addWidget(flash_group, 0, 1, 1, 1)
        try:
            main_grid.setColumnStretch(0, 3)
            main_grid.setColumnStretch(1, 2)
        except Exception:
            pass

        content_layout.addLayout(main_grid)
        
        # ========== 底部按钮 ==========
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        self.btn_save = QPushButton("保存")
        try:
            self.btn_save.setObjectName("primaryButton")
        except Exception:
            pass
        self.btn_save.clicked.connect(self._apply_and_close)
        btn_layout.addWidget(self.btn_save)
        
        self.btn_close = QPushButton("关闭")
        self.btn_close.clicked.connect(self.reject)
        btn_layout.addWidget(self.btn_close)
        
        layout.addWidget(scroll, 1)
        layout.addLayout(btn_layout)

        # 显式保存：不启用控件变更的实时自动应用

        try:
            self.chk_kline_1h.stateChanged.connect(lambda _s: self._on_kline_tf_changed(self.chk_kline_1h))
            self.chk_kline_4h.stateChanged.connect(lambda _s: self._on_kline_tf_changed(self.chk_kline_4h))
            self.chk_kline_1d.stateChanged.connect(lambda _s: self._on_kline_tf_changed(self.chk_kline_1d))
            self.chk_kline_1w.stateChanged.connect(lambda _s: self._on_kline_tf_changed(self.chk_kline_1w))
        except Exception:
            pass

        try:
            self.chk_trend_long.stateChanged.connect(lambda _s: self._on_trend_dir_changed(self.chk_trend_long))
            self.chk_trend_short.stateChanged.connect(lambda _s: self._on_trend_dir_changed(self.chk_trend_short))
        except Exception:
            pass

        try:
            self.chk_flash_enabled.stateChanged.connect(lambda _s: self._update_flash_enabled())
            self._update_flash_enabled()
        except Exception:
            pass

        try:
            self.chk_boll_enabled.stateChanged.connect(lambda _s: self._update_boll_hf_enabled())
            self._update_boll_hf_enabled()
        except Exception:
            pass

        try:
            self.chk_auto_enabled.stateChanged.connect(lambda _s: self._update_auto_enabled())
            self._update_auto_enabled()
        except Exception:
            pass

    def _on_kline_tf_changed(self, src: QCheckBox):
        try:
            if getattr(self, '_loading_settings', False):
                return
        except Exception:
            pass
        try:
            if not src.isChecked():
                if (not self.chk_kline_1h.isChecked() and not self.chk_kline_4h.isChecked() and
                        not self.chk_kline_1d.isChecked() and not self.chk_kline_1w.isChecked()):
                    self.chk_kline_1h.setChecked(True)
                return
        except Exception:
            return
        try:
            for cb in (self.chk_kline_1h, self.chk_kline_4h, self.chk_kline_1d, self.chk_kline_1w):
                if cb is not src:
                    cb.blockSignals(True)
                    cb.setChecked(False)
                    cb.blockSignals(False)
        except Exception:
            pass
        try:
            self._schedule_apply()
        except Exception:
            pass

    def _on_trend_dir_changed(self, src: QCheckBox):
        try:
            if getattr(self, '_loading_settings', False):
                return
        except Exception:
            pass

        try:
            if not src.isChecked():
                try:
                    self._schedule_apply()
                except Exception:
                    pass
                return
        except Exception:
            return

        try:
            other = self.chk_trend_short if src is self.chk_trend_long else self.chk_trend_long
            other.blockSignals(True)
            other.setChecked(False)
            other.blockSignals(False)
        except Exception:
            pass

        try:
            self._schedule_apply()
        except Exception:
            pass

    def _update_flash_enabled(self):
        # 暴涨暴跌：生效开关只控制是否运行，不应影响编辑体验
        return

    def _update_auto_enabled(self):
        # 自动化“启用”仅控制是否运行流程，不应影响编辑体验
        # 这里不再禁用任何输入控件，避免出现“无法输入/点击无响应”的错觉
        return

    def _update_boll_hf_enabled(self):
        try:
            on = bool(self.chk_boll_enabled.isChecked())
        except Exception:
            on = False
        # 启用布林时：禁用老的跟踪/止损/止盈参数，避免冲突
        try:
            for w in (getattr(self, 'spin_trailing_profit', None), getattr(self, 'spin_callback_rate', None), getattr(self, 'spin_stop_loss', None), getattr(self, 'spin_take_profit', None)):
                if w is not None:
                    w.setEnabled(not bool(on))
        except Exception:
            pass

    def _wire_auto_apply(self):
        try:
            # 阈值同步：trigger_threshold 和 boll_hf_min_profit_u 保持一致
            self.spin_trigger_threshold.valueChanged.connect(self._on_trigger_threshold_changed)
            self.spin_max_monitor.valueChanged.connect(lambda _v: self._schedule_apply())

            self.spin_trailing_profit.valueChanged.connect(lambda _v: self._schedule_apply())
            self.spin_callback_rate.valueChanged.connect(lambda _v: self._schedule_apply())
            self.spin_stop_loss.valueChanged.connect(lambda _v: self._schedule_apply())
            self.spin_take_profit.valueChanged.connect(lambda _v: self._schedule_apply())

            self.spin_box_near_res_pct.valueChanged.connect(lambda _v: self._schedule_apply())
            self.spin_box_near_sup_pct.valueChanged.connect(lambda _v: self._schedule_apply())
            self.spin_box_fuzzy_precision_pct.valueChanged.connect(lambda _v: self._schedule_apply())
            self.combo_box_signal_mode.currentIndexChanged.connect(lambda _v: self._schedule_apply())
            self.spin_box_rev_lookback.valueChanged.connect(lambda _v: self._schedule_apply())
            self.spin_box_rev_zone_pct.valueChanged.connect(lambda _v: self._schedule_apply())
            self.spin_box_rev_pullback_pct.valueChanged.connect(lambda _v: self._schedule_apply())
            self.spin_box_rev_confirm_bars.valueChanged.connect(lambda _v: self._schedule_apply())

            self.chk_boll_enabled.stateChanged.connect(lambda _s: self._schedule_apply())

            self.spin_boll_length.valueChanged.connect(lambda _v: self._schedule_apply())
            self.spin_boll_stddev.valueChanged.connect(lambda _v: self._schedule_apply())
            self.combo_boll_exec_tf.currentIndexChanged.connect(lambda _v: self._schedule_apply())
            self.combo_boll_filter_tf.currentIndexChanged.connect(lambda _v: self._schedule_apply())
            self.spin_boll_bw_min_exec.valueChanged.connect(lambda _v: self._schedule_apply())
            self.spin_boll_bw_min_filter.valueChanged.connect(lambda _v: self._schedule_apply())
            self.spin_boll_touch_k.valueChanged.connect(lambda _v: self._schedule_apply())
            self.spin_boll_confirm_n.valueChanged.connect(lambda _v: self._schedule_apply())
            self.spin_boll_cooldown_sec.valueChanged.connect(lambda _v: self._schedule_apply())
            # 阈值同步：boll_hf_min_profit_u 和 trigger_threshold 保持一致
            self.spin_boll_min_profit_u.valueChanged.connect(self._on_boll_min_profit_changed)
            self.chk_boll_mid_cross_exit.stateChanged.connect(lambda _s: self._schedule_apply())
            self.spin_boll_close_ratio_pct.valueChanged.connect(lambda _v: self._schedule_apply())
            self.spin_boll_trailing_profit_u.valueChanged.connect(lambda _v: self._schedule_apply())
            self.spin_boll_callback_rate.valueChanged.connect(lambda _v: self._schedule_apply())
            self.spin_boll_stop_loss_u.valueChanged.connect(lambda _v: self._schedule_apply())

            self.chk_auto_stoploss_enabled.stateChanged.connect(lambda _s: self._schedule_apply())
        except Exception:
            return

    def _apply_and_close(self):
        try:
            if getattr(self, '_apply_timer', None) is not None:
                try:
                    self._apply_timer.stop()
                except Exception:
                    pass
        except Exception:
            pass
        settings = None
        try:
            settings = self._collect_settings()
        except Exception:
            settings = None
        try:
            if isinstance(settings, dict):
                settings.pop('__force_apply', None)
        except Exception:
            pass
        try:
            self.accept()
        except Exception:
            try:
                self.close()
            except Exception:
                pass
        try:
            p = None
            try:
                p = self.parent()
            except Exception:
                p = None
            if p is not None and isinstance(settings, dict) and hasattr(p, '_schedule_apply_automation_settings'):
                s2 = dict(settings)
                QTimer.singleShot(0, lambda s3=s2: p._schedule_apply_automation_settings(s3))
        except Exception:
            pass

    def _apply_only(self):
        try:
            if hasattr(self, 'btn_save') and self.btn_save is not None:
                self.btn_save.setEnabled(False)
                self.btn_save.setText('保存中...')
        except Exception:
            pass

        try:
            self._force_apply_once = True
        except Exception:
            pass
        try:
            self._apply_settings_safe()
        except Exception:
            pass
        try:
            if hasattr(self, 'btn_save') and self.btn_save is not None:
                self.btn_save.setText('保存')
                self.btn_save.setEnabled(True)
        except Exception:
            pass

    def reject(self):
        try:
            super().reject()
        except Exception:
            try:
                self.close()
            except Exception:
                pass

    def closeEvent(self, event):
        try:
            super().closeEvent(event)
        except Exception:
            try:
                if event is not None:
                    event.accept()
            except Exception:
                pass

    def _on_trigger_threshold_changed(self, value):
        """触发阈值改变时，同步到布林线最小盈利阈值"""
        try:
            # 阻止信号循环
            self.spin_boll_min_profit_u.blockSignals(True)
            self.spin_boll_min_profit_u.setValue(float(value))
            self.spin_boll_min_profit_u.blockSignals(False)
        except Exception:
            pass
        # 触发应用
        self._schedule_apply()
    
    def _on_boll_min_profit_changed(self, value):
        """布林线最小盈利阈值改变时，同步到触发阈值"""
        try:
            # 阻止信号循环
            self.spin_trigger_threshold.blockSignals(True)
            self.spin_trigger_threshold.setValue(float(value))
            self.spin_trigger_threshold.blockSignals(False)
        except Exception:
            pass
        # 触发应用
        self._schedule_apply()
    
    def _schedule_apply(self):
        try:
            if not bool(getattr(self, '_auto_apply_enabled', False)):
                return
            if getattr(self, '_loading_settings', False):
                return
            if self._apply_timer is None:
                self._apply_timer = QTimer(self)
                self._apply_timer.setSingleShot(True)
                self._apply_timer.timeout.connect(self._apply_settings_safe)
            self._apply_timer.start(250)
        except Exception:
            return

    def _apply_settings_safe(self):
        try:
            self._apply_settings()
        except Exception:
            try:
                import traceback
                traceback.print_exc()
            except Exception:
                pass
    
    def _apply_style(self):
        self.setStyleSheet("""
            QDialog {
                background-color: #FFFFFF;
            }
            QGroupBox {
                font-weight: 700;
                font-size: 15px;
                border: 1px solid #E6E8EC;
                border-radius: 12px;
                padding: 6px;
                margin-top: 6px;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                subcontrol-position: top left;
                padding: 0 6px;
            }
            QLabel {
                color: #6B7280;
                font-size: 14px;
                font-weight: 700;
            }
            QDoubleSpinBox, QSpinBox {
                background-color: #FFFFFF;
                border: 1px solid #E6E8EC;
                border-radius: 8px;
                padding: 2px 6px;
                font-size: 14px;
                min-height: 24px;
            }
            QCheckBox {
                font-size: 13px;
                font-weight: 700;
                spacing: 6px;
            }
            QCheckBox::indicator {
                width: 14px;
                height: 14px;
            }
            QPushButton {
                background-color: #FFFFFF;
                border: 1px solid #E6E8EC;
                border-radius: 8px;
                padding: 6px 12px;
                font-weight: 600;
                font-size: 12px;
                min-height: 30px;
            }
            QPushButton:hover {
                background-color: #f2f4f7;
            }
            QPushButton#primaryButton {
                background-color: #2563EB;
                border-color: #2563EB;
                color: white;
            }
            QPushButton#primaryButton:hover {
                background-color: #1d4ed8;
            }
        """)
    
    def _update_color_button(self, button: QPushButton, color: QColor):
        button.setStyleSheet(f"""
            QPushButton {{
                background-color: {color.name()};
                border: 1px solid {color.darker(120).name()};
                color: white;
                font-weight: bold;
            }}
        """)
    
    def _pick_color(self, which: str):
        current = self._long_color if which == 'long' else self._short_color
        color = QColorDialog.getColor(current, self, f"选择{'多' if which == 'long' else '空'}头颜色")
        if color.isValid():
            if which == 'long':
                self._long_color = color
                self._update_color_button(self.btn_long_color, color)
            else:
                self._short_color = color
                self._update_color_button(self.btn_short_color, color)
            try:
                self._schedule_apply()
            except Exception:
                pass
    
    def _collect_settings(self) -> dict:
        try:
            k1h = bool(self.chk_kline_1h.isChecked())
            k4h = bool(self.chk_kline_4h.isChecked())
            k1d = bool(self.chk_kline_1d.isChecked())
            k1w = bool(self.chk_kline_1w.isChecked())
            if sum([1 if k1h else 0, 1 if k4h else 0, 1 if k1d else 0, 1 if k1w else 0]) != 1:
                k1h, k4h, k1d, k1w = True, False, False, False
        except Exception:
            k1h, k4h, k1d, k1w = True, False, False, False

        try:
            long_color = getattr(self, '_long_color', QColor("#16A34A")).name()
        except Exception:
            long_color = "#16A34A"
        try:
            short_color = getattr(self, '_short_color', QColor("#DC2626")).name()
        except Exception:
            short_color = "#DC2626"

        try:
            _auto_stoploss_enabled = bool(self.chk_auto_stoploss_enabled.isChecked()) if getattr(self, 'chk_auto_stoploss_enabled', None) is not None else False
        except Exception:
            _auto_stoploss_enabled = False

        settings = {
            'auto_enabled': self.chk_auto_enabled.isChecked(),
            'trigger_threshold': self.spin_trigger_threshold.value(),
            'max_monitor': self.spin_max_monitor.value(),

            'zd_len_grid': 150,
            'zd_offset_grid': 3,
            'zd_fractal_len': 5,
            'zd_use_macd': True,
            'zd_use_ema': True,
            'long_color': long_color,
            'short_color': short_color,
            'swap_colors': False,
            'trailing_profit': self.spin_trailing_profit.value(),
            'callback_rate': self.spin_callback_rate.value(),
            'stop_loss': self.spin_stop_loss.value(),
            'take_profit': self.spin_take_profit.value(),
            'trend_enabled': self.chk_trend_enabled.isChecked(),
            'trend_long': self.chk_trend_long.isChecked(),
            'trend_short': self.chk_trend_short.isChecked(),
            'kline_1h': k1h,
            'kline_4h': k4h,
            'kline_1d': k1d,
            'kline_1w': k1w,
            'pnl_trend_enabled': self.chk_pnl_trend_enabled.isChecked(),

            'box_enabled': self.chk_box_enabled.isChecked(),
            'box_near_res_pct': self.spin_box_near_res_pct.value(),
            'box_near_sup_pct': self.spin_box_near_sup_pct.value(),
            'box_fuzzy_precision_pct': float(self.spin_box_fuzzy_precision_pct.value()),
            'box_signal_mode': str(self.combo_box_signal_mode.currentData() or 'boundary'),
            'box_reversal_lookback': int(self.spin_box_rev_lookback.value()),
            'box_reversal_zone_pct': float(self.spin_box_rev_zone_pct.value()),
            'box_reversal_pullback_pct': float(self.spin_box_rev_pullback_pct.value()),
            'box_reversal_confirm_bars': int(self.spin_box_rev_confirm_bars.value()),
            'boll_enabled': self.chk_boll_enabled.isChecked(),
            'boll_length': int(self.spin_boll_length.value()),
            'boll_stddev': float(self.spin_boll_stddev.value()),

            'boll_hf_enabled': self.chk_boll_enabled.isChecked(),
            'boll_hf_exec_tf': str(self.combo_boll_exec_tf.currentData() or '15m'),
            'boll_hf_filter_tf': str(self.combo_boll_filter_tf.currentData() or '1h'),
            'boll_hf_bandwidth_min_exec_pct': float(self.spin_boll_bw_min_exec.value()),
            'boll_hf_bandwidth_min_filter_pct': float(self.spin_boll_bw_min_filter.value()),
            'boll_hf_touch_k': float(self.spin_boll_touch_k.value()),
            'boll_hf_confirm_n': int(self.spin_boll_confirm_n.value()),
            'boll_hf_cooldown_sec': int(self.spin_boll_cooldown_sec.value()),
            'boll_hf_min_profit_u': float(self.spin_boll_min_profit_u.value()),
            'boll_hf_mid_cross_exit': bool(self.chk_boll_mid_cross_exit.isChecked()),
            'boll_hf_close_ratio_pct': float(self.spin_boll_close_ratio_pct.value()),
            'boll_hf_trailing_profit_u': float(self.spin_boll_trailing_profit_u.value()),
            'boll_hf_callback_rate': float(self.spin_boll_callback_rate.value()),
            'boll_hf_stop_loss_u': float(self.spin_boll_stop_loss_u.value()),

            'flash_auto_execute': self.chk_flash_enabled.isChecked(),
            'flash_ret_1m_pct': self.spin_flash_ret_1m.value(),
            'flash_ret_3m_pct': self.spin_flash_ret_3m.value(),
            'flash_quote_vol_mult': self.spin_flash_quote_vol_mult.value(),
            'flash_quote_vol_ma_n': self.spin_flash_quote_vol_ma_n.value(),
            'flash_cooldown_min': 5,
            'flash_trailing_profit': self.spin_flash_trailing_profit.value(),
            'flash_callback_rate': self.spin_flash_callback_rate.value(),

            'auto_stoploss_enabled': _auto_stoploss_enabled,
        }
        try:
            if bool(getattr(self, '_force_apply_once', False)):
                settings['__force_apply'] = True
        except Exception:
            pass
        try:
            self._force_apply_once = False
        except Exception:
            pass
        return settings

    def _apply_settings(self):
        """应用设置"""
        settings = None
        try:
            settings = self._collect_settings()
        except Exception:
            settings = None
        try:
            if isinstance(settings, dict):
                self.settings_applied.emit(settings)
        except Exception:
            try:
                import traceback
                traceback.print_exc()
            except Exception:
                pass
    
    def load_settings(self, settings: dict):
        """加载设置"""
        if not settings:
            return
        
        try:
            self._loading_settings = True
        except Exception:
            pass
        
        try:
            self.chk_auto_enabled.setChecked(bool(settings.get('auto_enabled', False)))
        except Exception:
            pass

        self.spin_trigger_threshold.setValue(settings.get('trigger_threshold', 0.8))
        self.spin_max_monitor.setValue(settings.get('max_monitor', 50))

        try:
            self.spin_box_near_res_pct.setValue(float(settings.get('box_near_res_pct', 80) or 80))
            self.spin_box_near_sup_pct.setValue(float(settings.get('box_near_sup_pct', 80) or 80))
            self.spin_box_fuzzy_precision_pct.setValue(float(settings.get('box_fuzzy_precision_pct', 100) or 100))
        except Exception:
            pass

        try:
            m0 = str(settings.get('box_signal_mode', 'boundary') or 'boundary').strip().lower()
            idx = 0
            try:
                for i in range(int(self.combo_box_signal_mode.count())):
                    if str(self.combo_box_signal_mode.itemData(i) or '').strip().lower() == m0:
                        idx = int(i)
                        break
            except Exception:
                idx = 0
            try:
                self.combo_box_signal_mode.setCurrentIndex(int(idx))
            except Exception:
                pass
        except Exception:
            pass

        try:
            self.spin_box_rev_lookback.setValue(int(settings.get('box_reversal_lookback', 80) or 80))
            self.spin_box_rev_zone_pct.setValue(float(settings.get('box_reversal_zone_pct', 2.0) or 2.0))
            self.spin_box_rev_pullback_pct.setValue(float(settings.get('box_reversal_pullback_pct', 0.6) or 0.6))
            self.spin_box_rev_confirm_bars.setValue(int(settings.get('box_reversal_confirm_bars', 2) or 2))
        except Exception:
            pass

        try:
            self.chk_box_enabled.setChecked(bool(settings.get('box_enabled', False)))
        except Exception:
            pass

        self.spin_trailing_profit.setValue(settings.get('trailing_profit', 2.0))
        self.spin_callback_rate.setValue(settings.get('callback_rate', 0.5))
        self.spin_stop_loss.setValue(settings.get('stop_loss', 1.0))
        self.spin_take_profit.setValue(settings.get('take_profit', 2.0))
        
        try:
            self.chk_trend_enabled.setChecked(bool(settings.get('trend_enabled', False)))
        except Exception:
            pass
        self.chk_trend_long.setChecked(settings.get('trend_long', False))
        self.chk_trend_short.setChecked(settings.get('trend_short', False))

        try:
            k1h = bool(settings.get('kline_1h', True))
            k4h = bool(settings.get('kline_4h', False))
            k1d = bool(settings.get('kline_1d', False))
            k1w = bool(settings.get('kline_1w', False))
            if sum([1 if k1h else 0, 1 if k4h else 0, 1 if k1d else 0, 1 if k1w else 0]) != 1:
                k1h, k4h, k1d, k1w = True, False, False, False
            self.chk_kline_1h.setChecked(k1h)
            self.chk_kline_4h.setChecked(k4h)
            self.chk_kline_1d.setChecked(k1d)
            self.chk_kline_1w.setChecked(k1w)
        except Exception:
            pass
        
        try:
            self.chk_pnl_trend_enabled.setChecked(bool(settings.get('pnl_trend_enabled', False)))
        except Exception:
            pass

        try:
            self.chk_boll_enabled.setChecked(bool(settings.get('boll_enabled', False)))
            self.spin_boll_length.setValue(int(settings.get('boll_length', 20) or 20))
            self.spin_boll_stddev.setValue(float(settings.get('boll_stddev', 2.0) or 2.0))
        except Exception:
            pass

        try:
            hf_on = bool(settings.get('boll_hf_enabled', settings.get('boll_enabled', False)))
            try:
                self.chk_boll_enabled.setChecked(bool(hf_on))
            except Exception:
                pass
            try:
                tf0 = str(settings.get('boll_hf_exec_tf', '15m') or '15m')
                for i in range(int(self.combo_boll_exec_tf.count())):
                    if str(self.combo_boll_exec_tf.itemData(i) or '') == tf0:
                        self.combo_boll_exec_tf.setCurrentIndex(i)
                        break
            except Exception:
                pass
            try:
                tf1 = str(settings.get('boll_hf_filter_tf', '1h') or '1h')
                for i in range(int(self.combo_boll_filter_tf.count())):
                    if str(self.combo_boll_filter_tf.itemData(i) or '') == tf1:
                        self.combo_boll_filter_tf.setCurrentIndex(i)
                        break
            except Exception:
                pass
            try:
                self.spin_boll_bw_min_exec.setValue(float(settings.get('boll_hf_bandwidth_min_exec_pct', 0.8) or 0.8))
                self.spin_boll_bw_min_filter.setValue(float(settings.get('boll_hf_bandwidth_min_filter_pct', 1.1) or 1.1))
                self.spin_boll_touch_k.setValue(float(settings.get('boll_hf_touch_k', 0.96) or 0.96))
                self.spin_boll_confirm_n.setValue(int(settings.get('boll_hf_confirm_n', 1) or 1))
                self.spin_boll_cooldown_sec.setValue(int(settings.get('boll_hf_cooldown_sec', 90) or 90))
                self.spin_boll_min_profit_u.setValue(float(settings.get('boll_hf_min_profit_u', 0.12) or 0.12))
                self.chk_boll_mid_cross_exit.setChecked(bool(settings.get('boll_hf_mid_cross_exit', True)))
                self.spin_boll_close_ratio_pct.setValue(float(settings.get('boll_hf_close_ratio_pct', 100.0) or 100.0))
                self.spin_boll_trailing_profit_u.setValue(float(settings.get('boll_hf_trailing_profit_u', 0.12) or 0.12))
                self.spin_boll_callback_rate.setValue(float(settings.get('boll_hf_callback_rate', 0.35) or 0.35))
                self.spin_boll_stop_loss_u.setValue(float(settings.get('boll_hf_stop_loss_u', 0.20) or 0.20))
            except Exception:
                pass
        except Exception:
            pass

        

        try:
            self.chk_flash_enabled.setChecked(bool(settings.get('flash_auto_execute', False)))
            self.spin_flash_ret_1m.setValue(float(settings.get('flash_ret_1m_pct', 0.8) or 0.8))
            self.spin_flash_ret_3m.setValue(float(settings.get('flash_ret_3m_pct', 1.5) or 1.5))
            self.spin_flash_quote_vol_mult.setValue(float(settings.get('flash_quote_vol_mult', 2.5) or 2.5))
            self.spin_flash_quote_vol_ma_n.setValue(int(settings.get('flash_quote_vol_ma_n', 60) or 60))
            self.spin_flash_trailing_profit.setValue(float(settings.get('flash_trailing_profit', 1.0) or 1.0))
            self.spin_flash_callback_rate.setValue(float(settings.get('flash_callback_rate', 0.5) or 0.5))
        except Exception:
            pass

        try:
            self.chk_auto_stoploss_enabled.setChecked(bool(settings.get('auto_stoploss_enabled', False)))
        except Exception:
            pass

        try:
            self._update_auto_enabled()
            self._update_flash_enabled()
            self._update_boll_hf_enabled()
        except Exception:
            pass

        try:
            self._loading_settings = False
        except Exception:
            pass


if __name__ == '__main__':
    import sys
    from PyQt5.QtWidgets import QApplication

    app = QApplication(sys.argv)
    w = AutomationSettingsDialog()
    w.show()
    sys.exit(app.exec_())
