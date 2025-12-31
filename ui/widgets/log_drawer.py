# -*- coding: utf-8 -*-
"""
日志抽屉组件 - 右侧滑出的日志面板
"""

from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                             QPushButton, QTextEdit, QFrame, QTabBar,
                             QStackedWidget)
from PyQt5.QtCore import Qt, pyqtSignal, QPropertyAnimation, QEasingCurve, QRect
from PyQt5.QtGui import QFont


class LogDrawer(QWidget):
    """日志抽屉组件"""
    
    closed = pyqtSignal()
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self._is_open = False
        self._setup_ui()
        self._apply_style()
        
    def _setup_ui(self):
        self.setFixedWidth(380)
        
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        
        # 头部
        header = QFrame()
        header.setObjectName("drawerHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(12, 10, 12, 10)
        
        # Tab切换
        self.tab_bar = QTabBar()
        self.tab_bar.addTab("持仓日志")
        self.tab_bar.addTab("自动下单日志")
        self.tab_bar.currentChanged.connect(self._on_tab_changed)
        header_layout.addWidget(self.tab_bar)
        
        header_layout.addStretch()
        
        # 关闭按钮
        self.btn_close = QPushButton("关闭")
        self.btn_close.setObjectName("iconBtn")
        self.btn_close.clicked.connect(self._close_drawer)
        header_layout.addWidget(self.btn_close)
        
        layout.addWidget(header)
        
        # 日志内容区
        self.log_stack = QStackedWidget()
        
        # 持仓日志
        self.pos_log = QTextEdit()
        self.pos_log.setReadOnly(True)
        self.pos_log.setFont(QFont("Consolas", 11))
        self.log_stack.addWidget(self.pos_log)
        
        # 自动下单日志
        self.auto_log = QTextEdit()
        self.auto_log.setReadOnly(True)
        self.auto_log.setFont(QFont("Consolas", 11))
        self.log_stack.addWidget(self.auto_log)
        
        layout.addWidget(self.log_stack, 1)
    
    def _apply_style(self):
        self.setStyleSheet("""
            LogDrawer {
                background-color: #FFFFFF;
                border: 1px solid #E6E8EC;
                border-radius: 14px;
            }
            QFrame#drawerHeader {
                border-bottom: 1px solid #E6E8EC;
                background-color: #FFFFFF;
                border-top-left-radius: 14px;
                border-top-right-radius: 14px;
            }
            QTabBar::tab {
                background-color: #FFFFFF;
                border: 1px solid #E6E8EC;
                border-radius: 999px;
                padding: 6px 10px;
                margin-right: 6px;
                font-weight: bold;
                font-size: 12px;
                color: #6B7280;
            }
            QTabBar::tab:selected {
                background-color: #2563EB;
                border-color: #2563EB;
                color: white;
            }
            QPushButton#iconBtn {
                background-color: #FFFFFF;
                border: 1px solid #E6E8EC;
                border-radius: 999px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: bold;
                color: #6B7280;
            }
            QPushButton#iconBtn:hover {
                background-color: #f2f4f7;
            }
            QTextEdit {
                background-color: #FFFFFF;
                border: none;
                font-family: ui-monospace, Consolas, monospace;
                font-size: 11px;
                line-height: 1.45;
                padding: 10px 12px;
            }
        """)
    
    def _on_tab_changed(self, index):
        self.log_stack.setCurrentIndex(index)
    
    def _close_drawer(self):
        self._is_open = False
        self.closed.emit()
        self.hide()
    
    def open_drawer(self, tab_index: int = 0):
        """打开抽屉"""
        self._is_open = True
        self.tab_bar.setCurrentIndex(tab_index)
        self.show()
    
    def is_open(self) -> bool:
        return self._is_open
    
    def append_pos_log(self, message: str):
        """添加持仓日志"""
        self.pos_log.append(message)
        # 自动滚动到底部
        scrollbar = self.pos_log.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())
    
    def append_auto_log(self, message: str):
        """添加自动下单日志"""
        self.auto_log.append(message)
        scrollbar = self.auto_log.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())
    
    def clear_pos_log(self):
        """清空持仓日志"""
        self.pos_log.clear()
    
    def clear_auto_log(self):
        """清空自动下单日志"""
        self.auto_log.clear()
