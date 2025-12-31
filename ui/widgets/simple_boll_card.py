# -*- coding: utf-8 -*-
"""简化的布林线监控卡片 - 只显示币种名称和布林线图表"""

from PyQt5.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QPainter, QColor, QPen


class SimpleBollCard(QFrame):
    """简化的布林线监控卡片 - 只显示币种和实时布林线图表"""
    
    def __init__(self, symbol, period="15m", parent=None):
        super().__init__(parent)
        self._parent = parent
        self._symbol = symbol
        self._period = period
        self._price_history = []
        self._boll_history = []
        self._data_ready = False
        self._retry_count = 0
        self._max_retries = 10  # 最多重试10次（10秒）
        
        self.setObjectName('simpleBollCard')
        self.setStyleSheet("""
            QFrame#simpleBollCard {
                background: #FFFFFF;
                border: 1px solid #E6E8EC;
                border-radius: 10px;
            }
        """)
        
        # 卡片大小（压缩宽度）
        self.setMinimumWidth(140)
        self.setMaximumWidth(240)
        self.setMinimumHeight(160)
        self.setMaximumHeight(160)
        
        self._init_ui()
        
        # 延迟启动定时器（等待K线数据准备）
        QTimer.singleShot(3000, self._start_update_timer)  # 3秒后启动
    
    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 3, 4, 3)
        layout.setSpacing(1)
        
        # 顶部：币种名称和周期
        top_layout = QHBoxLayout()
        top_layout.setSpacing(3)
        top_layout.setContentsMargins(0, 0, 0, 0)
        
        self.lbl_symbol = QLabel(f"{self._symbol}")
        self.lbl_symbol.setStyleSheet(
            "font-size: 9pt; font-weight: 500; color: #111827; "
            "background: transparent; border: none; padding: 0;"
        )
        top_layout.addWidget(self.lbl_symbol, 1)
        
        # 当前价格和多空引导
        self.lbl_price_guide = QLabel("--")
        self.lbl_price_guide.setStyleSheet(
            "font-size: 8pt; color: #6B7280; "
            "background: transparent; border: none; padding: 0;"
        )
        top_layout.addWidget(self.lbl_price_guide)
        
        layout.addLayout(top_layout)
        
        # 布林线图表（占据剩余空间）
        self.chart_widget = SimpleBollChartWidget(self)
        layout.addWidget(self.chart_widget, 1)
    
    def _start_update_timer(self):
        """启动更新定时器"""
        try:
            # 定时更新（每秒）
            self._timer = QTimer()
            self._timer.timeout.connect(self._update_data)
            self._timer.start(1000)
            
            # 立即尝试获取数据
            self._update_data()
        except Exception as e:
            if hasattr(self._parent, 'logger'):
                self._parent.logger.log(f"❌ [{self._symbol}] 启动定时器失败: {e}")
    
    def _update_data(self):
        """更新布林线数据"""
        try:
            # 检查父窗口
            if not self._parent:
                if hasattr(self._parent, 'logger'):
                    self._parent.logger.log(f"⚠️ [{self._symbol}] 父窗口不存在")
                return
            
            # 检查realtime_boll_manager
            if not hasattr(self._parent, 'realtime_boll_manager'):
                if hasattr(self._parent, 'logger'):
                    self._parent.logger.log(f"⚠️ [{self._symbol}] realtime_boll_manager不存在")
                return
            
            manager = self._parent.realtime_boll_manager
            if not manager:
                if hasattr(self._parent, 'logger'):
                    self._parent.logger.log(f"⚠️ [{self._symbol}] realtime_boll_manager为空")
                return
            
            # 获取布林带数据
            bands = manager.get_boll_bands(self._symbol, self._period)
            
            if not bands:
                # 数据还没准备好，重试
                if not self._data_ready and self._retry_count < self._max_retries:
                    self._retry_count += 1
                return
            
            # 解析数据
            current_price = float(bands.get('current_price', 0) or 0)
            upper = float(bands.get('upper', 0) or 0)
            mid = float(bands.get('mid', 0) or 0)
            lower = float(bands.get('lower', 0) or 0)
            
            if current_price <= 0 or upper <= 0 or mid <= 0 or lower <= 0:
                # 数据无效，重试
                if not self._data_ready and self._retry_count < self._max_retries:
                    self._retry_count += 1
                return
            
            # 标记数据已准备
            if not self._data_ready:
                self._data_ready = True
            
            # 更新历史数据
            self._price_history.append(current_price)
            self._boll_history.append((upper, mid, lower))
            
            # 只保留最近60个点
            if len(self._price_history) > 60:
                self._price_history = self._price_history[-60:]
                self._boll_history = self._boll_history[-60:]
            
            # 更新价格和多空引导
            self._update_price_guide(current_price, upper, mid, lower)
            
            # 更新图表
            self.chart_widget.set_data(self._price_history, self._boll_history, current_price, upper, mid, lower)
            
        except Exception as e:
            if hasattr(self, '_parent') and hasattr(self._parent, 'logger'):
                self._parent.logger.log(f"❌ [{self._symbol}] 更新数据失败: {e}")
    
    def _update_price_guide(self, price, upper, mid, lower):
        """更新价格和多空引导"""
        try:
            # 计算价格位置
            if price >= upper:
                guide = "触上轨"
                color = "#DC2626"  # 红色
            elif price <= lower:
                guide = "触下轨"
                color = "#16A34A"  # 绿色
            elif price > mid:
                pct = (price - mid) / (upper - mid) * 100
                guide = f"上{pct:.0f}%"
                color = "#F59E0B"  # 橙色
            else:
                pct = (mid - price) / (mid - lower) * 100
                guide = f"下{pct:.0f}%"
                color = "#3B82F6"  # 蓝色
            
            # 格式化价格
            if price >= 100:
                price_str = f"{price:.2f}"
            elif price >= 1:
                price_str = f"{price:.4f}"
            else:
                price_str = f"{price:.6f}"
            
            self.lbl_price_guide.setText(f"{price_str} {guide}")
            self.lbl_price_guide.setStyleSheet(
                f"font-size: 8pt; color: {color}; font-weight: 600; "
                "background: transparent; border: none; padding: 0;"
            )
        except Exception:
            pass
    
    def get_symbol(self):
        """获取币种"""
        return self._symbol
    
    def cleanup(self):
        """清理资源"""
        try:
            self._timer.stop()
        except Exception:
            pass


class SimpleBollChartWidget(QWidget):
    """简化的布林线图表组件"""
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self._price_data = []
        self._boll_data = []
        self._current_price = 0
        self._current_upper = 0
        self._current_mid = 0
        self._current_lower = 0
        self.setMinimumHeight(100)
    
    def set_data(self, price_data, boll_data, current_price=0, upper=0, mid=0, lower=0):
        """设置数据并触发重绘"""
        self._price_data = list(price_data) if price_data else []
        self._boll_data = list(boll_data) if boll_data else []
        self._current_price = float(current_price)
        self._current_upper = float(upper)
        self._current_mid = float(mid)
        self._current_lower = float(lower)
        self.update()
    
    def paintEvent(self, event):
        """绘制布林线图表"""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        
        # 如果数据为空，显示提示文字
        if not self._price_data or not self._boll_data:
            painter.setPen(QColor("#9CA3AF"))
            painter.drawText(self.rect(), Qt.AlignCenter, "等待数据...")
            return
        
        width = self.width()
        height = self.height()
        margin = 5
        
        # 计算价格范围
        all_prices = []
        for price in self._price_data:
            all_prices.append(price)
        for upper, mid, lower in self._boll_data:
            all_prices.extend([upper, mid, lower])
        
        if not all_prices:
            return
        
        min_price = min(all_prices)
        max_price = max(all_prices)
        price_range = max_price - min_price
        
        if price_range == 0:
            price_range = 1
        
        def price_to_y(price):
            """将价格转换为Y坐标"""
            return height - margin - ((price - min_price) / price_range) * (height - 2 * margin)
        
        # 绘制布林带
        if len(self._boll_data) > 1:
            # 上轨（红色，较粗）
            pen = QPen(QColor("#EF4444"), 2)
            painter.setPen(pen)
            for i in range(len(self._boll_data) - 1):
                x1 = margin + i * (width - 2 * margin) / (len(self._boll_data) - 1)
                x2 = margin + (i + 1) * (width - 2 * margin) / (len(self._boll_data) - 1)
                y1 = price_to_y(self._boll_data[i][0])
                y2 = price_to_y(self._boll_data[i + 1][0])
                painter.drawLine(int(x1), int(y1), int(x2), int(y2))
            
            # 中轨（黄色，较粗）
            pen = QPen(QColor("#F59E0B"), 2)
            painter.setPen(pen)
            for i in range(len(self._boll_data) - 1):
                x1 = margin + i * (width - 2 * margin) / (len(self._boll_data) - 1)
                x2 = margin + (i + 1) * (width - 2 * margin) / (len(self._boll_data) - 1)
                y1 = price_to_y(self._boll_data[i][1])
                y2 = price_to_y(self._boll_data[i + 1][1])
                painter.drawLine(int(x1), int(y1), int(x2), int(y2))
            
            # 下轨（绿色，较粗）
            pen = QPen(QColor("#10B981"), 2)
            painter.setPen(pen)
            for i in range(len(self._boll_data) - 1):
                x1 = margin + i * (width - 2 * margin) / (len(self._boll_data) - 1)
                x2 = margin + (i + 1) * (width - 2 * margin) / (len(self._boll_data) - 1)
                y1 = price_to_y(self._boll_data[i][2])
                y2 = price_to_y(self._boll_data[i + 1][2])
                painter.drawLine(int(x1), int(y1), int(x2), int(y2))
        
        # 绘制价格线（深蓝色，较粗）
        if len(self._price_data) > 1:
            pen = QPen(QColor("#2563eb"), 2)
            painter.setPen(pen)
            for i in range(len(self._price_data) - 1):
                x1 = margin + i * (width - 2 * margin) / (len(self._price_data) - 1)
                x2 = margin + (i + 1) * (width - 2 * margin) / (len(self._price_data) - 1)
                y1 = price_to_y(self._price_data[i])
                y2 = price_to_y(self._price_data[i + 1])
                painter.drawLine(int(x1), int(y1), int(x2), int(y2))
