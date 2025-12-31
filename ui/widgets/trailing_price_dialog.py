# -*- coding: utf-8 -*-
"""
跟踪委托激活价格弹窗
显示平仓币种的跟踪委托激活价格，支持点击复制
"""

from PyQt5.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, 
                             QGridLayout, QFrame, QPushButton, QApplication,
                             QWidget, QScrollArea)
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont, QCursor


class ClickablePriceLabel(QLabel):
    """可点击复制的价格标签"""
    
    def __init__(self, price_text, parent=None):
        super().__init__(price_text, parent)
        self.price_text = price_text
        self.setAlignment(Qt.AlignCenter)
        self.setStyleSheet("""
            QLabel {
                background-color: #f0f0f0;
                border: 1px solid #ccc;
                border-radius: 4px;
                padding: 8px 12px;
                font-size: 12px;
                font-weight: bold;
            }
            QLabel:hover {
                background-color: #e0e0e0;
                border-color: #2196F3;
                cursor: pointer;
            }
        """)
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setToolTip("点击复制")
    
    def mousePressEvent(self, event):
        """点击复制到剪贴板"""
        if event.button() == Qt.LeftButton:
            clipboard = QApplication.clipboard()
            clipboard.setText(self.price_text)
            # 临时改变样式表示已复制
            self.setStyleSheet("""
                QLabel {
                    background-color: #4CAF50;
                    border: 1px solid #388E3C;
                    border-radius: 4px;
                    padding: 8px 12px;
                    font-size: 12px;
                    font-weight: bold;
                    color: white;
                }
            """)
            # 使用定时器恢复样式
            from PyQt5.QtCore import QTimer
            QTimer.singleShot(500, self._restore_style)
        super().mousePressEvent(event)
    
    def _restore_style(self):
        """恢复原始样式"""
        self.setStyleSheet("""
            QLabel {
                background-color: #f0f0f0;
                border: 1px solid #ccc;
                border-radius: 4px;
                padding: 8px 12px;
                font-size: 12px;
                font-weight: bold;
            }
            QLabel:hover {
                background-color: #e0e0e0;
                border-color: #2196F3;
                cursor: pointer;
            }
        """)


class TrailingPriceDialog(QDialog):
    """跟踪委托激活价格弹窗"""
    
    def __init__(self, positions_data, profit_trigger_u, parent=None):
        """
        Args:
            positions_data: 持仓数据列表，每项包含 symbol, position_side, amount, mark_price
            profit_trigger_u: 跟踪盈利触发金额(U)
            parent: 父窗口
        """
        super().__init__(parent)
        self.positions_data = positions_data
        self.profit_trigger_u = profit_trigger_u
        self._setup_ui()
    
    def _setup_ui(self):
        """设置UI"""
        self.setWindowTitle("跟踪委托激活价格")
        self.setMinimumWidth(400)
        self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint)
        
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        
        # 标题说明
        title_label = QLabel(f"跟踪盈利触发: {self.profit_trigger_u}U | 点击价格即可复制")
        title_label.setStyleSheet("font-weight: bold; color: #333; padding: 5px;")
        layout.addWidget(title_label)
        
        # 滚动区域
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        
        content_widget = QWidget()
        content_layout = QVBoxLayout(content_widget)
        content_layout.setSpacing(8)
        
        # 按币种分组显示
        for pos in self.positions_data:
            symbol = pos.get('symbol', '')
            position_side = pos.get('position_side', '')
            amount = abs(pos.get('amount', 0))
            current_price = pos.get('mark_price', 0)
            
            # 计算激活价格
            activation_price = self._calculate_activation_price(
                current_price, amount, position_side
            )
            
            # 创建单行显示
            row_frame = QFrame()
            row_frame.setStyleSheet("""
                QFrame {
                    background-color: white;
                    border: 1px solid #ddd;
                    border-radius: 6px;
                    padding: 5px;
                }
            """)
            row_layout = QHBoxLayout(row_frame)
            row_layout.setContentsMargins(10, 8, 10, 8)
            
            # 币种名称
            symbol_label = QLabel(f"{symbol}")
            symbol_label.setStyleSheet(f"font-weight: bold; font-size: 13px;")
            symbol_label.setFixedWidth(120)
            row_layout.addWidget(symbol_label)
            
            # 对手方方向标签（平掉多单后开空，平掉空单后开多）
            opposite_side = "空" if position_side == "LONG" else "多"
            opposite_color = "#f44336" if position_side == "LONG" else "#4CAF50"
            side_label = QLabel(f"[{opposite_side}方]")
            side_label.setStyleSheet(f"color: {opposite_color}; font-weight: bold;")
            side_label.setFixedWidth(50)
            row_layout.addWidget(side_label)
            
            # 当前价格
            current_label = QLabel(f"当前: {current_price:.6f}".rstrip('0').rstrip('.'))
            current_label.setStyleSheet("color: #666; font-size: 11px;")
            current_label.setFixedWidth(120)
            row_layout.addWidget(current_label)
            
            # 激活价格（可点击复制）
            price_text = f"{activation_price:.6f}".rstrip('0').rstrip('.')
            price_label = ClickablePriceLabel(price_text)
            row_layout.addWidget(price_label)
            
            row_layout.addStretch()
            
            content_layout.addWidget(row_frame)
        
        content_layout.addStretch()
        scroll.setWidget(content_widget)
        layout.addWidget(scroll)
        
        # 底部按钮
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.close)
        btn_layout.addWidget(btn_close)
        
        layout.addLayout(btn_layout)
        
        # 调整窗口大小
        self.adjustSize()
        if self.height() > 500:
            self.resize(self.width(), 500)
    
    def _calculate_activation_price(self, current_price, quantity, position_side):
        """
        计算对手方跟踪委托的激活价格
        
        当平掉多单后，需要在对手方（空方）设置跟踪委托
        当平掉空单后，需要在对手方（多方）设置跟踪委托
        
        公式（对手方视角）:
        平掉多单后开空单: 空单跟踪激活价 = 当前价格 - (触发盈利金额 / 数量)
        平掉空单后开多单: 多单跟踪激活价 = 当前价格 + (触发盈利金额 / 数量)
        """
        try:
            quantity = float(quantity)
            if quantity <= 0:
                return current_price
            
            # 计算每单位的价格变动
            price_per_unit = self.profit_trigger_u / quantity
            
            # 对手方视角：平掉多单后开空单，空单需要价格下跌才盈利
            # 对手方视角：平掉空单后开多单，多单需要价格上涨才盈利
            if position_side.upper() == "LONG":  # 平掉多单后，对手方是空单
                activation_price = current_price - price_per_unit  # 空单激活价格
            else:  # 平掉空单后，对手方是多单
                activation_price = current_price + price_per_unit  # 多单激活价格
            
            return activation_price
            
        except Exception:
            return current_price
