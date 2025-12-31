# -*- coding: utf-8 -*-
"""实时布林线监控窗口

显示当前价格与布林带的实时关系，用于监控自动平仓是否正常执行。
"""

from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, 
    QPushButton, QComboBox, QTableWidget, QTableWidgetItem,
    QHeaderView, QWidget
)
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QFont, QColor
from datetime import datetime


class RealtimeBollMonitor(QDialog):
    """实时布林线监控窗口"""
    
    def __init__(self, parent=None, symbol=None):
        super().__init__(parent)
        self._parent = parent
        self._symbol = symbol or "BTCUSDT"
        self._period = "15m"
        
        self.setWindowTitle(f"实时布林线监控 - {self._symbol}")
        self.setMinimumWidth(600)
        self.setMinimumHeight(400)
        
        self._init_ui()
        
        # 定时刷新（每秒更新一次）
        self._timer = QTimer()
        self._timer.timeout.connect(self._update_data)
        self._timer.start(1000)
        
        # 立即更新一次
        self._update_data()
    
    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        
        # 顶部控制栏
        top_bar = QHBoxLayout()
        
        top_bar.addWidget(QLabel("币种:"))
        self.lbl_symbol = QLabel(self._symbol)
        self.lbl_symbol.setStyleSheet("font-weight: bold; font-size: 14px;")
        top_bar.addWidget(self.lbl_symbol)
        
        top_bar.addWidget(QLabel("周期:"))
        self.combo_period = QComboBox()
        self.combo_period.addItems(["5m", "15m", "30m", "1h", "4h"])
        self.combo_period.setCurrentText(self._period)
        self.combo_period.currentTextChanged.connect(self._on_period_changed)
        top_bar.addWidget(self.combo_period)
        
        top_bar.addStretch()
        
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.close)
        top_bar.addWidget(btn_close)
        
        layout.addLayout(top_bar)
        
        # 当前状态显示
        status_group = QWidget()
        status_layout = QVBoxLayout(status_group)
        status_layout.setContentsMargins(10, 10, 10, 10)
        status_group.setStyleSheet(
            "background-color: #f8f9fa; border: 1px solid #dee2e6; border-radius: 8px;"
        )
        
        # 当前价格
        price_layout = QHBoxLayout()
        price_layout.addWidget(QLabel("当前价格:"))
        self.lbl_current_price = QLabel("--")
        self.lbl_current_price.setStyleSheet("font-size: 18px; font-weight: bold; color: #2563eb;")
        price_layout.addWidget(self.lbl_current_price)
        price_layout.addStretch()
        status_layout.addLayout(price_layout)
        
        # 布林带数据
        boll_layout = QHBoxLayout()
        
        # 上轨
        upper_layout = QVBoxLayout()
        upper_layout.addWidget(QLabel("上轨"))
        self.lbl_upper = QLabel("--")
        self.lbl_upper.setStyleSheet("font-size: 14px; font-weight: bold; color: #f59e0b;")
        upper_layout.addWidget(self.lbl_upper)
        boll_layout.addLayout(upper_layout)
        
        # 中轨
        mid_layout = QVBoxLayout()
        mid_layout.addWidget(QLabel("中轨"))
        self.lbl_mid = QLabel("--")
        self.lbl_mid.setStyleSheet("font-size: 14px; font-weight: bold; color: #3b82f6;")
        mid_layout.addWidget(self.lbl_mid)
        boll_layout.addLayout(mid_layout)
        
        # 下轨
        lower_layout = QVBoxLayout()
        lower_layout.addWidget(QLabel("下轨"))
        self.lbl_lower = QLabel("--")
        self.lbl_lower.setStyleSheet("font-size: 14px; font-weight: bold; color: #f59e0b;")
        lower_layout.addWidget(self.lbl_lower)
        boll_layout.addLayout(lower_layout)
        
        # 带宽
        bw_layout = QVBoxLayout()
        bw_layout.addWidget(QLabel("带宽%"))
        self.lbl_bw = QLabel("--")
        self.lbl_bw.setStyleSheet("font-size: 14px; font-weight: bold;")
        bw_layout.addWidget(self.lbl_bw)
        boll_layout.addLayout(bw_layout)
        
        status_layout.addLayout(boll_layout)
        
        # 触及状态
        touch_layout = QHBoxLayout()
        touch_layout.addWidget(QLabel("触及状态:"))
        self.lbl_touch_status = QLabel("--")
        self.lbl_touch_status.setStyleSheet("font-size: 16px; font-weight: bold;")
        touch_layout.addWidget(self.lbl_touch_status)
        touch_layout.addStretch()
        status_layout.addLayout(touch_layout)
        
        # 更新时间
        time_layout = QHBoxLayout()
        time_layout.addWidget(QLabel("更新时间:"))
        self.lbl_update_time = QLabel("--")
        time_layout.addWidget(self.lbl_update_time)
        time_layout.addStretch()
        status_layout.addLayout(time_layout)
        
        layout.addWidget(status_group)
        
        # 历史触及记录
        layout.addWidget(QLabel("最近触及记录:"))
        
        self.table = QTableWidget()
        self.table.setColumnCount(4)
        self.table.setHorizontalHeaderLabels(["时间", "方向", "价格", "触及类型"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setMaximumHeight(150)
        layout.addWidget(self.table)
        
        # 历史记录
        self._touch_history = []
    
    def _on_period_changed(self, period):
        """周期变化回调"""
        self._period = period
        self._update_data()
    
    def _update_data(self):
        """更新数据"""
        try:
            if not self._parent or not hasattr(self._parent, 'realtime_boll_manager'):
                return
            
            manager = self._parent.realtime_boll_manager
            
            # 获取布林带数据
            bands = manager.get_boll_bands(self._symbol, self._period)
            if not bands:
                return
            
            # 更新显示
            current_price = bands.get('current_price', 0)
            upper = bands.get('upper', 0)
            mid = bands.get('mid', 0)
            lower = bands.get('lower', 0)
            bw_pct = bands.get('bw_pct', 0)
            
            self.lbl_current_price.setText(f"{current_price:.6f}")
            self.lbl_upper.setText(f"{upper:.6f}")
            self.lbl_mid.setText(f"{mid:.6f}")
            self.lbl_lower.setText(f"{lower:.6f}")
            self.lbl_bw.setText(f"{bw_pct:.2f}%")
            
            # 检查触及状态
            touch_k = 0.96
            touch_status = "正常"
            touch_color = "#6b7280"
            
            if upper > mid:
                upper_threshold = mid + touch_k * (upper - mid)
                if current_price >= upper_threshold:
                    touch_status = "触及上轨 (多头信号，应平空头)"
                    touch_color = "#dc2626"
                    self._add_touch_record("上轨", current_price)
            
            if mid > lower:
                lower_threshold = mid - touch_k * (mid - lower)
                if current_price <= lower_threshold:
                    touch_status = "触及下轨 (空头信号，应平多头)"
                    touch_color = "#16a34a"
                    self._add_touch_record("下轨", current_price)
            
            # 检查中轨穿越
            if hasattr(self, '_last_price') and self._last_price:
                if self._last_price >= mid and current_price < mid:
                    touch_status = "向下穿过中轨 (多头信号，应平空头)"
                    touch_color = "#dc2626"
                    self._add_touch_record("中轨↓", current_price)
                elif self._last_price <= mid and current_price > mid:
                    touch_status = "向上穿过中轨 (空头信号，应平多头)"
                    touch_color = "#16a34a"
                    self._add_touch_record("中轨↑", current_price)
            
            self._last_price = current_price
            
            self.lbl_touch_status.setText(touch_status)
            self.lbl_touch_status.setStyleSheet(f"font-size: 16px; font-weight: bold; color: {touch_color};")
            
            # 更新时间
            now = datetime.now().strftime("%H:%M:%S")
            self.lbl_update_time.setText(now)
            
        except Exception as e:
            pass
    
    def _add_touch_record(self, direction, price):
        """添加触及记录"""
        now = datetime.now().strftime("%H:%M:%S")
        
        # 避免重复记录（1秒内相同方向）
        if self._touch_history:
            last_record = self._touch_history[-1]
            if last_record[1] == direction and (datetime.now() - last_record[4]).total_seconds() < 1:
                return
        
        touch_type = "触及" if direction in ["上轨", "下轨"] else "穿越"
        self._touch_history.append((now, direction, price, touch_type, datetime.now()))
        
        # 只保留最近20条
        if len(self._touch_history) > 20:
            self._touch_history = self._touch_history[-20:]
        
        # 更新表格
        self._update_table()
    
    def _update_table(self):
        """更新表格"""
        self.table.setRowCount(len(self._touch_history))
        
        for i, record in enumerate(reversed(self._touch_history)):
            time_str, direction, price, touch_type, _ = record
            
            self.table.setItem(i, 0, QTableWidgetItem(time_str))
            self.table.setItem(i, 1, QTableWidgetItem(direction))
            self.table.setItem(i, 2, QTableWidgetItem(f"{price:.6f}"))
            self.table.setItem(i, 3, QTableWidgetItem(touch_type))
            
            # 设置颜色
            if "上轨" in direction or "↓" in direction:
                color = QColor(220, 38, 38)  # 红色
            else:
                color = QColor(22, 163, 74)  # 绿色
            
            for j in range(4):
                item = self.table.item(i, j)
                if item:
                    item.setForeground(color)
    
    def closeEvent(self, event):
        """关闭事件"""
        if hasattr(self, '_timer'):
            self._timer.stop()
        event.accept()
