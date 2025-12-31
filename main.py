# -*- coding: utf-8 -*-
"""
虾米拼命吃 - 统一交易管理系统
主入口文件

整合版本: 手工平仓 + 自动下单 + 自动平仓
技术栈: Python 3.x + PyQt5 + Binance Futures API
"""

import sys
import os

# 添加项目根目录到路径
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PyQt5.QtWidgets import QApplication, QDesktopWidget
from PyQt5.QtCore import Qt, QCoreApplication
from PyQt5.QtGui import QFont, QFontDatabase


def setup_environment():
    """设置运行环境"""
    # 高DPI支持
    QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    
    # 禁用Qt调试输出
    os.environ["QT_LOGGING_RULES"] = "*.debug=false;*.warning=false"


def get_adaptive_font_size():
    """根据屏幕分辨率计算自适应字体大小"""
    app = QApplication.instance()
    if app is None:
        return 10
    
    screen = app.primaryScreen()
    if screen is None:
        return 10
    
    # 获取屏幕DPI和分辨率
    dpi = screen.logicalDotsPerInch()
    geometry = screen.geometry()
    width = geometry.width()
    height = geometry.height()
    
    # 根据分辨率和DPI计算字体大小
    # 基准: 1920x1080 @ 96 DPI = 10pt
    base_width = 1920
    base_dpi = 96
    base_font_size = 10
    
    # 计算缩放因子
    width_factor = width / base_width
    dpi_factor = dpi / base_dpi
    
    # 综合计算字体大小
    font_size = base_font_size * min(width_factor, 1.5) * min(dpi_factor, 1.5)
    
    # 限制范围 9-14pt
    font_size = max(9, min(14, int(font_size)))
    
    return font_size


def main():
    """主函数"""
    # 设置环境
    setup_environment()

    try:
        import PyQt5.QtWebEngineWidgets  # noqa: F401
    except Exception:
        pass
    
    # 创建应用
    app = QApplication(sys.argv)
    
    # 设置应用信息
    app.setApplicationName("虾米吃肉，量化交易管理系统")
    app.setApplicationVersion("1.0.0")
    app.setOrganizationName("XiamiTrading")
    
    # 计算自适应字体大小
    font_size = get_adaptive_font_size()
    
    # 设置默认字体 - 使用清晰的字体
    font = QFont("Microsoft YaHei UI", font_size)
    font.setStyleStrategy(QFont.PreferAntialias)
    app.setFont(font)
    
    # 设置样式
    app.setStyle("Fusion")
    
    # 导入并创建主窗口
    from ui import main_window as _mw
    try:
        import hashlib
        p = getattr(_mw, '__file__', '')
        print(f"[BOOT] ui.main_window file = {p}")
        if p and os.path.exists(p):
            data = open(p, 'rb').read()
            print(f"[BOOT] ui.main_window sha1 = {hashlib.sha1(data).hexdigest()} size={len(data)}")
    except Exception:
        pass
    MainWindow = _mw.MainWindow
    
    window = MainWindow()
    window.show()
    
    # 运行应用
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
