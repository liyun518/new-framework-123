# -*- coding: utf-8 -*-
"""
余额监控器 - 监控账户余额和风险
"""

import time
from typing import Dict
from PyQt5.QtCore import QThread, pyqtSignal

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api.signed_requests import signed_get
from utils.helpers import safe_float


class BalanceMonitor(QThread):
    """余额监控器，运行在独立线程中"""
    
    # 信号定义
    balance_updated = pyqtSignal(dict)   # 余额数据更新
    risk_warning = pyqtSignal(str)       # 风险预警
    
    def __init__(self, api_manager, logger=None):
        super().__init__()
        self.api_manager = api_manager
        self.logger = logger
        self.running = True
        self.refresh_interval = 15  # 刷新间隔（秒）
        
        # 风险阈值
        self.margin_ratio_warning = 20.0  # 保证金率预警阈值
        self.available_balance_warning = 10.0  # 可用余额预警阈值
        
        # 缓存
        self._balance_cache: Dict = {}
        self._cache_time = 0
    
    def run(self):
        """线程主循环"""
        while self.running:
            try:
                balance_info = self.fetch_balance()
                
                if balance_info:
                    self.balance_updated.emit(balance_info)
                    self._check_risk(balance_info)
                
            except Exception as e:
                if self.logger:
                    self.logger.log(f"余额监控异常: {e}")
            
            time.sleep(self.refresh_interval)
    
    def fetch_balance(self, force_refresh: bool = False) -> Dict:
        """获取余额信息"""
        current_time = time.time()
        
        # 检查缓存
        if not force_refresh and current_time - self._cache_time < 5:
            return self._balance_cache
        
        balance_info = {
            "total_wallet_balance": 0.0,
            "total_unrealized_profit": 0.0,
            "total_margin_balance": 0.0,
            "available_balance": 0.0,
            "max_withdraw_amount": 0.0,
            "margin_ratio": 0.0,
            "position_initial_margin": 0.0,
            "open_order_initial_margin": 0.0,
            "used_margin": 0.0,
            "available_margin": 0.0,
            "warning": ""
        }
        
        try:
            api = self.api_manager.get_read_api()
            if not api:
                return balance_info
            
            key, secret = api
            data = signed_get("/fapi/v2/account", key=key, secret=secret)
            
            if not data or 'assets' not in data:
                return balance_info
            
            # 查找USDT资产
            for asset in data.get('assets', []):
                if asset.get('asset') == 'USDT':
                    balance_info["total_wallet_balance"] = safe_float(asset.get('walletBalance', 0))
                    balance_info["total_unrealized_profit"] = safe_float(asset.get('unrealizedProfit', 0))
                    balance_info["total_margin_balance"] = safe_float(asset.get('marginBalance', 0))
                    balance_info["available_balance"] = safe_float(asset.get('availableBalance', 0))
                    balance_info["max_withdraw_amount"] = safe_float(asset.get('maxWithdrawAmount', 0))
                    break
            
            # 计算保证金相关数据
            positions = data.get('positions', [])
            total_position_initial_margin = 0.0
            total_open_order_initial_margin = 0.0
            
            for pos in positions:
                total_position_initial_margin += safe_float(pos.get('positionInitialMargin', 0))
                total_open_order_initial_margin += safe_float(pos.get('openOrderInitialMargin', 0))
            
            balance_info["position_initial_margin"] = total_position_initial_margin
            balance_info["open_order_initial_margin"] = total_open_order_initial_margin

            used_margin = float(total_position_initial_margin) + float(total_open_order_initial_margin)
            balance_info["used_margin"] = used_margin
            try:
                balance_info["available_margin"] = float(balance_info["total_margin_balance"]) - float(used_margin)
            except Exception:
                balance_info["available_margin"] = 0.0

            denom = used_margin
            if denom > 0:
                balance_info["margin_ratio"] = (balance_info["total_margin_balance"] / denom) * 100
            
            # 更新缓存
            self._balance_cache = balance_info
            self._cache_time = current_time
            
        except Exception as e:
            if self.logger:
                self.logger.log(f"获取余额数据失败: {e}")
        
        return balance_info
    
    def _check_risk(self, balance_info: Dict):
        """检查风险"""
        warnings = []
        
        # 检查保证金率
        margin_ratio = balance_info.get("margin_ratio", 0)
        if margin_ratio > 0 and margin_ratio < self.margin_ratio_warning:
            warnings.append(f"⚠️ 保证金率较低: {margin_ratio:.2f}%")
        
        # 检查可用余额
        available = balance_info.get("available_balance", 0)
        if available < self.available_balance_warning:
            warnings.append(f"⚠️ 可用余额较低: {available:.2f} USDT")

        # 检查可用保证金（更贴近仓位风险口径）
        try:
            avm = float(balance_info.get('available_margin', 0) or 0)
        except Exception:
            avm = 0.0
        if avm < float(self.available_balance_warning):
            warnings.append(f"⚠️ 可用保证金较低: {avm:.2f} USDT")
        
        # 检查最大可提现金额
        max_withdraw = balance_info.get("max_withdraw_amount", 0)
        if max_withdraw < 5:
            warnings.append(f"⚠️ 可提现金额较低: {max_withdraw:.2f} USDT")
        
        if warnings:
            warning_msg = " | ".join(warnings)
            balance_info["warning"] = warning_msg
            self.risk_warning.emit(warning_msg)
    
    def get_balance(self) -> Dict:
        """获取缓存的余额数据"""
        return self._balance_cache
    
    def set_refresh_interval(self, interval: int):
        """设置刷新间隔"""
        self.refresh_interval = max(10, interval)
    
    def set_warning_thresholds(self, margin_ratio: float = None, available_balance: float = None):
        """设置预警阈值"""
        if margin_ratio is not None:
            self.margin_ratio_warning = margin_ratio
        if available_balance is not None:
            self.available_balance_warning = available_balance
    
    def stop(self):
        """停止监控"""
        self.running = False
    
    def refresh_now(self):
        """立即刷新"""
        balance = self.fetch_balance(force_refresh=True)
        if balance:
            self.balance_updated.emit(balance)
