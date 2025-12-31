# -*- coding: utf-8 -*-
"""
日志查看器组件
"""

from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QTextEdit, 
                             QPushButton, QCheckBox, QFileDialog)
from PyQt5.QtCore import Qt, pyqtSlot
from PyQt5.QtGui import QTextCursor
from datetime import datetime


class LogViewer(QWidget):
    """日志查看器"""
    
    MAX_LINES = 1000
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self._auto_scroll = True
        self._line_count = 0
        self._setup_ui()
    
    def _setup_ui(self):
        """设置UI"""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        
        # 日志文本框
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setLineWrapMode(QTextEdit.WidgetWidth)
        layout.addWidget(self.log_text)
        
        # 底部按钮栏
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(8)
        
        self.btn_clear = QPushButton("清空日志")
        self.btn_clear.clicked.connect(self.clear)
        btn_layout.addWidget(self.btn_clear)
        
        self.btn_export = QPushButton("导出日志")
        self.btn_export.clicked.connect(self._export_log)
        btn_layout.addWidget(self.btn_export)
        
        btn_layout.addStretch()
        
        self.chk_auto_scroll = QCheckBox("自动滚动")
        self.chk_auto_scroll.setChecked(True)
        self.chk_auto_scroll.stateChanged.connect(self._on_auto_scroll_changed)
        btn_layout.addWidget(self.chk_auto_scroll)
        
        layout.addLayout(btn_layout)
    
    @pyqtSlot(str)
    def append_log(self, message: str):
        """添加日志"""
        self._line_count += 1
        
        # 限制行数
        if self._line_count > self.MAX_LINES:
            self._trim_lines()
        
        # 添加日志
        self.log_text.append(message)
        
        # 自动滚动
        if self._auto_scroll:
            self.log_text.moveCursor(QTextCursor.End)
    
    def _trim_lines(self):
        """裁剪多余行"""
        cursor = self.log_text.textCursor()
        cursor.movePosition(QTextCursor.Start)
        cursor.movePosition(QTextCursor.Down, QTextCursor.KeepAnchor, 100)
        cursor.removeSelectedText()
        self._line_count -= 100
    
    def clear(self):
        """清空日志"""
        self.log_text.clear()
        self._line_count = 0
    
    def _export_log(self):
        """导出日志"""
        filename = f"log_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
        path, _ = QFileDialog.getSaveFileName(
            self, "导出日志", filename, "文本文件 (*.txt)"
        )
        
        if path:
            try:
                with open(path, 'w', encoding='utf-8') as f:
                    f.write(self.log_text.toPlainText())
            except Exception as e:
                print(f"导出日志失败: {e}")
    
    def _on_auto_scroll_changed(self, state):
        """自动滚动状态改变"""
        self._auto_scroll = state == Qt.Checked
