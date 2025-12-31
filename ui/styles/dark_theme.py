# -*- coding: utf-8 -*-
"""
主题样式 - 白色简洁主题，支持分辨率自适应
"""


class DarkTheme:
    """白色简洁主题（保留类名兼容）"""
    
    # 颜色定义 - 白色简洁风格
    COLORS = {
        'bg_primary': '#ffffff',
        'bg_secondary': '#f5f5f5',
        'bg_tertiary': '#e8e8e8',
        'bg_hover': '#e0e0e0',
        'bg_selected': '#cce5ff',
        
        'text_primary': '#333333',
        'text_secondary': '#666666',
        'text_disabled': '#999999',
        
        'accent': '#1890ff',
        'accent_hover': '#40a9ff',
        
        'success': '#52c41a',
        'warning': '#faad14',
        'error': '#ff4d4f',
        'info': '#1890ff',
        
        'border': '#d9d9d9',
        'border_focus': '#1890ff',
        
        'profit': '#52c41a',
        'loss': '#ff4d4f',
    }
    
    @classmethod
    def get_stylesheet(cls) -> str:
        """获取完整样式表 - 白色简洁风格"""
        return f"""
            /* 全局样式 - 简洁清晰 */
            QWidget {{
                background-color: {cls.COLORS['bg_primary']};
                color: {cls.COLORS['text_primary']};
            }}
            
            /* 主窗口 */
            QMainWindow {{
                background-color: {cls.COLORS['bg_primary']};
            }}
            
            /* 标签页 */
            QTabWidget::pane {{
                border: 1px solid {cls.COLORS['border']};
                background-color: {cls.COLORS['bg_secondary']};
                border-radius: 4px;
            }}
            
            QTabBar::tab {{
                background-color: {cls.COLORS['bg_tertiary']};
                color: {cls.COLORS['text_secondary']};
                padding: 8px 16px;
                margin-right: 2px;
                border-top-left-radius: 4px;
                border-top-right-radius: 4px;
            }}
            
            QTabBar::tab:selected {{
                background-color: {cls.COLORS['bg_secondary']};
                color: {cls.COLORS['text_primary']};
                border-bottom: 2px solid {cls.COLORS['accent']};
            }}
            
            QTabBar::tab:hover:!selected {{
                background-color: {cls.COLORS['bg_hover']};
            }}
            
            /* 按钮 */
            QPushButton {{
                background-color: {cls.COLORS['bg_tertiary']};
                color: {cls.COLORS['text_primary']};
                border: 1px solid {cls.COLORS['border']};
                padding: 6px 16px;
                border-radius: 4px;
                min-width: 60px;
            }}
            
            QPushButton:hover {{
                background-color: {cls.COLORS['bg_hover']};
                border-color: {cls.COLORS['accent']};
            }}
            
            QPushButton:pressed {{
                background-color: {cls.COLORS['accent']};
            }}
            
            QPushButton:disabled {{
                background-color: {cls.COLORS['bg_tertiary']};
                color: {cls.COLORS['text_disabled']};
            }}
            
            QPushButton#primaryButton {{
                background-color: {cls.COLORS['accent']};
                border-color: {cls.COLORS['accent']};
            }}
            
            QPushButton#primaryButton:hover {{
                background-color: {cls.COLORS['accent_hover']};
            }}
            
            QPushButton#successButton {{
                background-color: {cls.COLORS['success']};
                border-color: {cls.COLORS['success']};
                color: #ffffff;
            }}
            
            QPushButton#dangerButton {{
                background-color: {cls.COLORS['error']};
                border-color: {cls.COLORS['error']};
                color: #ffffff;
            }}
            
            QPushButton#primaryButton {{
                color: #ffffff;
            }}
            
            /* 输入框 */
            QLineEdit, QSpinBox, QDoubleSpinBox {{
                background-color: {cls.COLORS['bg_tertiary']};
                color: {cls.COLORS['text_primary']};
                border: 1px solid {cls.COLORS['border']};
                padding: 6px;
                border-radius: 4px;
            }}
            
            QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
                border-color: {cls.COLORS['border_focus']};
            }}
            
            QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
                background-color: {cls.COLORS['bg_secondary']};
                color: {cls.COLORS['text_disabled']};
            }}
            
            /* 下拉框 */
            QComboBox {{
                background-color: {cls.COLORS['bg_tertiary']};
                color: {cls.COLORS['text_primary']};
                border: 1px solid {cls.COLORS['border']};
                padding: 6px;
                border-radius: 4px;
            }}
            
            QComboBox:hover {{
                border-color: {cls.COLORS['accent']};
            }}
            
            QComboBox::drop-down {{
                border: none;
                width: 20px;
            }}
            
            QComboBox QAbstractItemView {{
                background-color: {cls.COLORS['bg_tertiary']};
                color: {cls.COLORS['text_primary']};
                selection-background-color: {cls.COLORS['bg_selected']};
            }}
            
            /* 表格 */
            QTableWidget {{
                background-color: {cls.COLORS['bg_secondary']};
                color: {cls.COLORS['text_primary']};
                gridline-color: {cls.COLORS['border']};
                border: 1px solid {cls.COLORS['border']};
                border-radius: 4px;
            }}
            
            QTableWidget::item {{
                padding: 4px;
            }}
            
            QTableWidget::item:selected {{
                background-color: {cls.COLORS['bg_selected']};
            }}
            
            QHeaderView::section {{
                background-color: {cls.COLORS['bg_tertiary']};
                color: {cls.COLORS['text_primary']};
                padding: 6px;
                border: none;
                border-right: 1px solid {cls.COLORS['border']};
                border-bottom: 1px solid {cls.COLORS['border']};
            }}
            
            /* 滚动条 */
            QScrollBar:vertical {{
                background-color: {cls.COLORS['bg_secondary']};
                width: 12px;
                margin: 0;
            }}
            
            QScrollBar::handle:vertical {{
                background-color: {cls.COLORS['bg_hover']};
                min-height: 20px;
                border-radius: 6px;
                margin: 2px;
            }}
            
            QScrollBar::handle:vertical:hover {{
                background-color: {cls.COLORS['text_secondary']};
            }}
            
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0;
            }}
            
            QScrollBar:horizontal {{
                background-color: {cls.COLORS['bg_secondary']};
                height: 12px;
                margin: 0;
            }}
            
            QScrollBar::handle:horizontal {{
                background-color: {cls.COLORS['bg_hover']};
                min-width: 20px;
                border-radius: 6px;
                margin: 2px;
            }}
            
            /* 分组框 */
            QGroupBox {{
                border: 1px solid {cls.COLORS['border']};
                border-radius: 4px;
                margin-top: 8px;
                padding-top: 8px;
            }}
            
            QGroupBox::title {{
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 5px;
                color: {cls.COLORS['text_secondary']};
            }}
            
            /* 复选框 */
            QCheckBox {{
                spacing: 8px;
            }}
            
            /* 单选按钮 */
            QRadioButton {{
                spacing: 8px;
            }}
            
            /* 文本编辑器 */
            QTextEdit, QPlainTextEdit {{
                background-color: {cls.COLORS['bg_tertiary']};
                color: {cls.COLORS['text_primary']};
                border: 1px solid {cls.COLORS['border']};
                border-radius: 4px;
            }}
            
            /* 标签 */
            QLabel {{
                color: {cls.COLORS['text_primary']};
            }}
            
            QLabel#titleLabel {{
                font-size: 12pt;
                font-weight: bold;
            }}
            
            QLabel#subtitleLabel {{
                color: {cls.COLORS['text_secondary']};
            }}
            
            /* 状态栏 */
            QStatusBar {{
                background-color: {cls.COLORS['bg_tertiary']};
                color: {cls.COLORS['text_secondary']};
            }}
            
            /* 菜单 */
            QMenuBar {{
                background-color: {cls.COLORS['bg_tertiary']};
                color: {cls.COLORS['text_primary']};
            }}
            
            QMenuBar::item:selected {{
                background-color: {cls.COLORS['bg_hover']};
            }}
            
            QMenu {{
                background-color: {cls.COLORS['bg_tertiary']};
                color: {cls.COLORS['text_primary']};
                border: 1px solid {cls.COLORS['border']};
            }}
            
            QMenu::item:selected {{
                background-color: {cls.COLORS['bg_selected']};
            }}
            
            /* 工具提示 */
            QToolTip {{
                background-color: {cls.COLORS['bg_tertiary']};
                color: {cls.COLORS['text_primary']};
                border: 1px solid {cls.COLORS['border']};
                padding: 4px;
            }}
        """
    
    @classmethod
    def get_profit_color(cls, pnl: float) -> str:
        """获取盈亏颜色"""
        if pnl > 0:
            return cls.COLORS['profit']
        elif pnl < 0:
            return cls.COLORS['loss']
        return cls.COLORS['text_primary']
