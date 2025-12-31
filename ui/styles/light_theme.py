# -*- coding: utf-8 -*-
"""
浅色专业终端主题 - 基于 ui_terminal_mock.html 设计
"""


class LightTheme:
    """浅色主题样式"""
    
    COLORS = {
        'bg': '#F6F7F9',
        'panel': '#FFFFFF',
        'border': '#E6E8EC',
        'text': '#1F2328',
        'muted': '#6B7280',
        'primary': '#2563EB',
        'success': '#16A34A',
        'warn': '#F59E0B',
        'danger': '#DC2626',
        'side_long': '#16A34A',
        'side_short': '#DC2626',
    }
    
    @staticmethod
    def get_stylesheet():
        """获取完整样式表"""
        c = LightTheme.COLORS
        return f"""
            /* 全局样式 */
            QMainWindow, QWidget {{
                background-color: {c['bg']};
                color: {c['text']};
                font-family: "Segoe UI", "Microsoft YaHei UI", system-ui, Arial, sans-serif;
                font-size: 12px;
            }}
            
            /* 面板/卡片样式 */
            QFrame, QGroupBox {{
                background-color: {c['panel']};
                border: 1px solid {c['border']};
                border-radius: 10px;
            }}
            
            QGroupBox {{
                font-weight: bold;
                font-size: 13px;
                padding-top: 16px;
                margin-top: 8px;
            }}
            
            QGroupBox::title {{
                subcontrol-origin: margin;
                subcontrol-position: top left;
                padding: 4px 8px;
                color: {c['text']};
            }}
            
            /* 标签页样式 */
            QTabWidget::pane {{
                border: 1px solid {c['border']};
                border-radius: 10px;
                background-color: {c['panel']};
            }}
            
            QTabBar::tab {{
                background-color: {c['panel']};
                border: 1px solid {c['border']};
                border-radius: 999px;
                padding: 6px 12px;
                margin-right: 6px;
                font-weight: bold;
                font-size: 12px;
                color: {c['muted']};
            }}
            
            QTabBar::tab:selected {{
                background-color: {c['primary']};
                border-color: {c['primary']};
                color: white;
            }}
            
            QTabBar::tab:hover:!selected {{
                background-color: #f2f4f7;
            }}
            
            /* 按钮样式 */
            QPushButton {{
                background-color: {c['panel']};
                border: 1px solid {c['border']};
                border-radius: 8px;
                padding: 4px 10px;
                font-weight: 600;
                font-size: 11px;
                min-height: 24px;
                color: {c['text']};
            }}
            
            QPushButton:hover {{
                background-color: #f2f4f7;
            }}
            
            QPushButton:pressed {{
                background-color: #e5e7eb;
            }}
            
            QPushButton#primaryButton, QPushButton[primary="true"] {{
                background-color: {c['primary']};
                border-color: {c['primary']};
                color: white;
            }}
            
            QPushButton#primaryButton:hover, QPushButton[primary="true"]:hover {{
                background-color: #1d4ed8;
            }}
            
            QPushButton#successButton, QPushButton[success="true"] {{
                background-color: {c['success']};
                border-color: {c['success']};
                color: white;
            }}
            
            QPushButton#dangerButton, QPushButton[danger="true"] {{
                background-color: {c['danger']};
                border-color: {c['danger']};
                color: white;
            }}
            
            QPushButton.danger-lite {{
                background-color: {c['panel']};
                border-color: #f2c0c0;
                color: {c['danger']};
            }}
            
            /* 表格样式 */
            QTableWidget, QTableView {{
                background-color: {c['panel']};
                border: 1px solid {c['border']};
                border-radius: 12px;
                gridline-color: #f0f2f5;
                selection-background-color: #e0e7ff;
                selection-color: {c['text']};
            }}
            
            QTableWidget::item, QTableView::item {{
                padding: 6px 8px;
                border-bottom: 1px solid #f0f2f5;
            }}
            
            QHeaderView::section {{
                background-color: #f7f8fb;
                color: {c['muted']};
                font-size: 11px;
                font-weight: bold;
                padding: 8px 10px;
                border: none;
                border-bottom: 1px solid {c['border']};
            }}
            
            /* 输入框样式 */
            QLineEdit, QTextEdit, QPlainTextEdit {{
                background-color: {c['panel']};
                border: 1px solid {c['border']};
                border-radius: 10px;
                padding: 6px 8px;
                font-size: 12px;
                selection-background-color: #c7d2fe;
            }}
            
            QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus {{
                border-color: {c['primary']};
            }}
            
            /* 下拉框样式 */
            QComboBox {{
                background-color: {c['panel']};
                border: 1px solid {c['border']};
                border-radius: 10px;
                padding: 6px 8px;
                font-size: 12px;
                min-height: 24px;
            }}
            
            QComboBox::drop-down {{
                border: none;
                width: 20px;
            }}
            
            QComboBox::down-arrow {{
                image: none;
                border-left: 4px solid transparent;
                border-right: 4px solid transparent;
                border-top: 5px solid {c['muted']};
                margin-right: 8px;
            }}
            
            QComboBox QAbstractItemView {{
                background-color: {c['panel']};
                border: 1px solid {c['border']};
                border-radius: 10px;
                selection-background-color: #f2f4f7;
            }}
            
            /* 数值输入框样式 */
            QSpinBox, QDoubleSpinBox {{
                background-color: {c['panel']};
                border: 1px solid {c['border']};
                border-radius: 10px;
                padding: 4px 8px;
                font-size: 12px;
                min-height: 24px;
            }}
            
            QSpinBox::up-button, QDoubleSpinBox::up-button,
            QSpinBox::down-button, QDoubleSpinBox::down-button {{
                width: 16px;
                border: none;
            }}
            
            /* 复选框样式 */
            QCheckBox {{
                font-size: 12px;
                spacing: 8px;
            }}
            
            /* 滚动条样式 */
            QScrollBar:vertical {{
                background-color: {c['bg']};
                width: 10px;
                border-radius: 5px;
            }}
            
            QScrollBar::handle:vertical {{
                background-color: #d1d5db;
                border-radius: 5px;
                min-height: 30px;
            }}
            
            QScrollBar::handle:vertical:hover {{
                background-color: #9ca3af;
            }}
            
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0px;
            }}
            
            QScrollBar:horizontal {{
                background-color: {c['bg']};
                height: 10px;
                border-radius: 5px;
            }}
            
            QScrollBar::handle:horizontal {{
                background-color: #d1d5db;
                border-radius: 5px;
                min-width: 30px;
            }}
            
            /* 进度条样式 */
            QProgressBar {{
                background-color: #e5e7eb;
                border: none;
                border-radius: 5px;
                height: 8px;
                text-align: center;
            }}
            
            QProgressBar::chunk {{
                background-color: {c['primary']};
                border-radius: 5px;
            }}
            
            /* 标签样式 */
            QLabel {{
                color: {c['text']};
            }}
            
            QLabel.muted {{
                color: {c['muted']};
            }}
            
            QLabel.success {{
                color: {c['success']};
            }}
            
            QLabel.danger {{
                color: {c['danger']};
            }}
            
            /* 状态栏样式 */
            QStatusBar {{
                background-color: {c['panel']};
                border-top: 1px solid {c['border']};
            }}
            
            /* 工具提示样式 */
            QToolTip {{
                background-color: {c['panel']};
                border: 1px solid {c['border']};
                border-radius: 6px;
                padding: 6px 8px;
                color: {c['text']};
            }}
            
            /* 分隔线样式 */
            QFrame[frameShape="4"], QFrame[frameShape="5"] {{
                background-color: {c['border']};
                max-height: 1px;
                max-width: 1px;
            }}
            
            /* 标签/徽章样式 */
            .tag {{
                background-color: {c['panel']};
                border: 1px solid {c['border']};
                border-radius: 999px;
                padding: 4px 8px;
                font-size: 11px;
                color: {c['muted']};
            }}
            
            .tag-lock {{
                background-color: #fff7ed;
                border-color: #fcd9a5;
                color: #b45309;
            }}
            
            /* 数值样式 */
            .num {{
                font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
            }}
            
            .pnl-pos {{
                color: {c['success']};
                font-weight: bold;
            }}
            
            .pnl-neg {{
                color: {c['danger']};
                font-weight: bold;
            }}
        """
    
    @staticmethod
    def get_topbar_style():
        """获取顶部状态栏样式"""
        c = LightTheme.COLORS
        return f"""
            QFrame#topbar {{
                background-color: {c['panel']};
                border: 1px solid {c['border']};
                border-radius: 10px;
                padding: 6px 10px;
            }}
        """
    
    @staticmethod
    def get_card_style():
        """获取卡片样式"""
        c = LightTheme.COLORS
        return f"""
            QFrame.card {{
                background-color: {c['panel']};
                border: 1px solid {c['border']};
                border-radius: 10px;
                box-shadow: 0 1px 2px rgba(16,24,40,.06);
            }}
        """
